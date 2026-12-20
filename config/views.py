from django.conf import settings
from django.http import JsonResponse
from django.db import connection
from django.utils import timezone


def health_check(request):
    """API health status and database connectivity check."""
    db_ok = True
    db_status = "healthy"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception as e:
        db_ok = False
        db_status = f"unhealthy: {str(e)}" if settings.DEBUG else "unhealthy"

    payload = {
        "status": "online" if db_ok else "degraded",
        "service": "CV Dhana Putra Mandiri Backend API",
        "timestamp": timezone.now().isoformat(),
        "database": db_status,
    }
    if settings.DEBUG:
        payload["modules"] = {
            "inventory": "/api/inventory/",
            "finance": "/api/finance/",
            "hr": "/api/hr/",
            "reports": "/api/finance/reports/",
        }
    return JsonResponse(payload, status=200 if db_ok else 503)
