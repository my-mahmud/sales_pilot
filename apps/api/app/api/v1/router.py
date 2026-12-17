from fastapi import APIRouter

from app.api.v1 import (
    ai,
    analytics,
    auth,
    billing,
    book,
    campaigns,
    companies,
    contacts,
    dashboard,
    email_sender_settings,
    email_templates,
    emails,
    health,
    inbox,
    integrations,
    lead_sources,
    leads,
    meetings,
    notifications,
    organizations,
    reports,
    track,
    unsubscribe,
    verification,
    webhooks,
)
from app.api.v1 import icp
from app.api.v1 import crm
from app.api.v1 import audiences

router = APIRouter()
router.include_router(auth.router)
router.include_router(organizations.router)
# Before leads/contacts: owns /leads/bulk/verify-email and /contacts/bulk/verify-email.
router.include_router(verification.router)
# Before leads/contacts too: owns /leads/bulk/enrich, /contacts/bulk/enrich.
router.include_router(icp.router)
router.include_router(leads.router)
router.include_router(lead_sources.router)
router.include_router(companies.router)
router.include_router(contacts.router)
router.include_router(crm.router)
router.include_router(audiences.router)
router.include_router(ai.router)
router.include_router(email_templates.router)
router.include_router(emails.router)
router.include_router(email_sender_settings.router)
router.include_router(unsubscribe.router)
router.include_router(track.router)
router.include_router(webhooks.router)
router.include_router(analytics.router)
router.include_router(inbox.router)
router.include_router(integrations.router)
router.include_router(meetings.router)
router.include_router(book.router)
router.include_router(campaigns.campaigns_router)
router.include_router(campaigns.sequences_router)
router.include_router(campaigns.sequence_steps_router)
router.include_router(campaigns.campaign_leads_router)
router.include_router(campaigns.campaign_step_runs_router)
router.include_router(dashboard.router)
router.include_router(reports.router)
router.include_router(notifications.router)
router.include_router(billing.router)
router.include_router(health.router)
