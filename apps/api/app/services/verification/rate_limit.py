"""Redis fixed-window limiter shared by every API and worker process, so a
provider's per-second limit holds across all workers. Keys:
  ev:rl:{provider}:{org}:{second}   provider requests per second
  ev:rl:domain:{domain}:{minute}     Reacher SMTP checks per target domain per minute
If Redis is unreachable the limiter lets calls through rather than blocking
verification; the providers' own 429s are still handled by the runner."""

import asyncio
import time

import structlog
from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = structlog.get_logger(__name__)

MAX_WAIT_SECONDS = 120.0
REACHER_PER_DOMAIN_PER_MINUTE = 30


class RateLimiter:
    def __init__(self, redis: Redis | None) -> None:
        self.redis = redis

    async def acquire(self, key: str, limit: int, window_seconds: int) -> None:
        if self.redis is None or limit <= 0:
            return
        waited = 0.0
        while True:
            now = time.time()
            window = int(now // window_seconds)
            bucket = f"ev:rl:{key}:{window}"
            try:
                count = await self.redis.incr(bucket)
                if count == 1:
                    await self.redis.expire(bucket, window_seconds * 2)
            except RedisError as exc:
                logger.warning("verification_rate_limiter_unavailable", error=str(exc))
                return
            if count <= limit:
                return
            sleep_for = (window + 1) * window_seconds - now + 0.01
            if waited + sleep_for > MAX_WAIT_SECONDS:
                return  # give up waiting; the provider's own limit still protects us
            waited += sleep_for
            await asyncio.sleep(sleep_for)
