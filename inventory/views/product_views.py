from django.core.cache import cache
from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from core.permissions import DEFAULT_PERMISSIONS, READ_ALL, DIREKTUR_ADMIN, MANAGEMENT
from inventory.models import Product
from inventory.serializers import ProductSerializer
from inventory.services.abc_service import calculate_abc_classification
from inventory.services.ai_forecast_service import generate_ai_inventory_forecast


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all().prefetch_related('price_tiers')
    serializer_class = ProductSerializer
    permission_classes = DEFAULT_PERMISSIONS
    role_access = {
        'read': READ_ALL,
        'write': DIREKTUR_ADMIN,
        'stock_estimation': READ_ALL,
        'abc_analysis': MANAGEMENT,
        'ai_forecast': MANAGEMENT,
    }
    filterset_fields = ['is_active', 'abc_class', 'uom', 'brand']
    search_fields = ['sku', 'name', 'brand']

    @action(detail=False, methods=['get'], url_path='abc-analysis')
    def abc_analysis(self, request):
        cache_key = 'inv:abc_analysis'
        result = cache.get(cache_key)
        if result is None:
            result = calculate_abc_classification()
            cache.set(cache_key, result, timeout=60)
        res = Response(result, status=status.HTTP_200_OK)
        res['Cache-Control'] = 'private, max-age=30'
        return res

    @action(detail=False, methods=['get'], url_path='ai-forecast')
    def ai_forecast(self, request):
        horizon = request.query_params.get('horizon_days', 30)
        lookback = request.query_params.get('lookback_days', 30)
        try:
            horizon_int = int(horizon)
            lookback_int = int(lookback)
        except (TypeError, ValueError):
            return Response(
                {'error': 'Parameter horizon_days dan lookback_days harus berupa angka.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        cache_key = f'inv:ai_forecast:{horizon_int}:{lookback_int}'
        result = cache.get(cache_key)
        if result is None:
            result = generate_ai_inventory_forecast(horizon_days=horizon_int, lookback_days=lookback_int)
            cache.set(cache_key, result, timeout=120)
        res = Response(result, status=status.HTTP_200_OK)
        res['Cache-Control'] = 'private, max-age=30'
        return res


    @action(detail=False, methods=['get'], url_path='stock-estimation')
    def stock_estimation(self, request):
        products = self.filter_queryset(self.get_queryset().filter(is_active=True))
        results = []
        for p in products:
            days = p.estimated_days_of_stock
            results.append({
                'id': p.id,
                'sku': p.sku,
                'name': p.name,
                'brand': p.brand,
                'package_size': p.package_size,
                'uom': p.uom,
                'current_stock': str(p.current_stock),
                'daily_consumption_rate': str(p.daily_consumption_rate),
                'estimated_stock_days': float(days),
                'is_stock_below_lead_time': days < p.lead_time_days,
                'lead_time_days': p.lead_time_days,
                'abc_class': p.abc_class,
            })
        return Response(results, status=status.HTTP_200_OK)
