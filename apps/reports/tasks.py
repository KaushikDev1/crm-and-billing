import logging

from celery import shared_task
from django.core.mail import EmailMessage

from apps.billing.services.history import APPROVERS
from apps.tenants.context import tenant_scope
from apps.tenants.models import Membership, Tenant
from .exports import pdf_bytes
from .models import ReportExport
from .sales import sales_report

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def prepare_report(tenant_id, job_id):
    """Only IDs cross the broker. Claim once, then recheck access before sending."""
    cafe = Tenant.objects.get(pk=tenant_id)
    with tenant_scope(cafe):
        jobs = ReportExport.objects.filter(pk=job_id)
        if not jobs.filter(state="queued").update(state="running"):
            return
        try:
            job = jobs.get()
            allowed = Membership.objects.filter(user_id=job.owner_id, user__is_active=True,
                                                role__in=APPROVERS, is_active=True,
                                                tenant__is_active=True)
            if not allowed.exists():
                jobs.update(state="failed")
                return
            data = pdf_bytes(sales_report(job.start, job.end, job.interval), cafe.name)
            jobs.update(pdf=data)
            emailed = False
            if job.recipient and allowed.filter(user__email=job.recipient).exists():
                message = EmailMessage(
                    subject=f"Sales report {job.start} to {job.end}",
                    body=f"Attached is your {cafe.name} sales report in INR.",
                    to=[job.recipient],
                )
                message.attach("sales.pdf", data, "application/pdf")
                emailed = bool(message.send())
            jobs.update(state="ready", emailed=emailed)
        except Exception:
            jobs.update(state="failed")
            logger.exception("Report job %s failed for tenant %s", job_id, tenant_id)
            raise
