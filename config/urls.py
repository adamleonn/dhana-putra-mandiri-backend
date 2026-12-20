import os
from django.conf import settings
from django.contrib import admin
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView, SpectacularRedocView
from .views import health_check

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', health_check, name='api-root'),
    path('api/health/', health_check, name='api-health'),

    # Domain Apps
    path('api/core/', include('core.urls')),
    path('api/inventory/', include('inventory.urls')),
    path('api/finance/', include('finance.urls')),
    path('api/hr/', include('hr.urls')),
]

# OpenAPI Schema & Interactive Docs: aktif di development, atau opt-in via ENABLE_API_DOCS=True di production
if settings.DEBUG or os.getenv('ENABLE_API_DOCS', 'False').strip().lower() in ('true', '1', 'yes'):
    urlpatterns += [
        path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
        path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
        path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    ]
