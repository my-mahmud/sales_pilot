"""ICP / enrichment list filters shared by the leads and contacts lists."""

import uuid

from sqlalchemy import or_, select

from app.models.crm.icp import IcpScore


def icp_conditions(
    model,
    record_type: str,
    *,
    icp_profile_id: uuid.UUID | None = None,
    score_min: float | None = None,
    score_max: float | None = None,
    bands: list[str] | None = None,
    seniority: list[str] | None = None,
    department: list[str] | None = None,
    enrichment_status: list[str] | None = None,
) -> list:
    """With `icp_profile_id` the score/band filters apply to that profile's
    score; without it, to the record's primary ICP score. Band "none" = not
    scored (or insufficient data)."""
    conditions: list = []
    if icp_profile_id is not None:
        sub = select(IcpScore.record_id).where(
            IcpScore.record_type == record_type, IcpScore.profile_id == icp_profile_id,
        )
        if score_min is not None:
            sub = sub.where(IcpScore.score >= score_min)
        if score_max is not None:
            sub = sub.where(IcpScore.score <= score_max)
        if bands:
            named = [b for b in bands if b != "none"]
            band_conditions = [IcpScore.band.in_(named)] if named else []
            if "none" in bands:
                band_conditions.append(IcpScore.band.is_(None))
            sub = sub.where(or_(*band_conditions))
        conditions.append(model.id.in_(sub))
    else:
        if score_min is not None:
            conditions.append(model.icp_score >= score_min)
        if score_max is not None:
            conditions.append(model.icp_score <= score_max)
        if bands:
            named = [b for b in bands if b != "none"]
            band_conditions = [model.icp_band.in_(named)] if named else []
            if "none" in bands:
                band_conditions.append(model.icp_band.is_(None))
            conditions.append(or_(*band_conditions))
    if seniority:
        named = [s for s in seniority if s != "unknown"]
        sen_conditions = [model.seniority.in_(named)] if named else []
        if "unknown" in seniority:
            sen_conditions.append(model.seniority.is_(None))
        conditions.append(or_(*sen_conditions))
    if department:
        conditions.append(model.department.in_(department))
    if enrichment_status:
        named = [s for s in enrichment_status if s != "not_enriched"]
        enr_conditions = [model.enrichment_status.in_(named)] if named else []
        if "not_enriched" in enrichment_status:
            enr_conditions.append(model.enrichment_status.is_(None))
        conditions.append(or_(*enr_conditions))
    return conditions
