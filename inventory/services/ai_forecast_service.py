"""
AI Demand Forecasting & Smart Reorder Recommendation Service.

Menggabungkan:
1. Statistical Demand Forecasting (Weighted Moving Average + Linear Trend Regression)
   berbasis histori mutasi keluar (StockMovement OUT) untuk memprediksi permintaan
   7 hari & 30 hari ke depan, Reorder Point (ROP), dan saran jumlah restock.
2. Optional Generative AI Executive Insight via Google Gemini API (Free Tier)
   bila `GEMINI_API_KEY` diset pada environment; otomatis fallback ke ringkasan
   analitik lokal jika API key tidak dikonfigurasi atau tidak terjangkau.
"""

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
from urllib import request as urllib_request
from urllib.error import URLError, HTTPError

from django.core.cache import cache
from django.db.models import Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from inventory.models import Product, StockMovement


def _linear_trend_slope(values: list[float]) -> float:
    """Hitung kemiringan tren harian (Ordinary Least Squares) dari deret waktu."""
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    numerator = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    return (numerator / denominator) if denominator > 0 else 0.0


def _weighted_moving_average(values: list[float]) -> float:
    """Weighted Moving Average yang memberi bobot lebih tinggi pada hari terbaru."""
    if not values:
        return 0.0
    weights = list(range(1, len(values) + 1))
    return sum(v * w for v, w in zip(values, weights)) / sum(weights)


def _generate_gemini_summary(summary_payload: dict) -> tuple[str, str]:
    """
    Opsional: panggil Gemini API (Free Tier) untuk ringkasan eksekutif Bahasa Indonesia.
    Mengembalikan (summary_text, provider_name).
    """
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    model = os.getenv('GEMINI_MODEL', 'gemini-2.5-flash').strip() or 'gemini-2.5-flash'

    if not api_key:
        return _build_local_executive_summary(summary_payload), 'local-statistical-engine'

    payload_digest = hashlib.sha256(
        json.dumps(summary_payload, sort_keys=True, ensure_ascii=False).encode('utf-8')
    ).hexdigest()[:16]
    cache_key = f"ai_forecast_summary:{model}:{payload_digest}"
    cached = cache.get(cache_key)
    if cached:
        return cached, f'gemini:{model}:cached'

    prompt = (
        "Anda adalah asisten AI manajemen persediaan & keuangan untuk distributor minyak goreng "
        "CV Dhana Putra Mandiri. Berdasarkan data prediksi stok JSON berikut, buat ringkasan "
        "eksekutif singkat (maksimal 4 poin) dalam Bahasa Indonesia berisi prioritas restock "
        "dan risiko kehabisan stok:\n"
        f"{json.dumps(summary_payload, ensure_ascii=False)}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {'temperature': 0.3, 'maxOutputTokens': 350},
    }).encode('utf-8')

    req = urllib_request.Request(
        url,
        data=body,
        headers={
            'Content-Type': 'application/json',
            'x-goog-api-key': api_key,
        },
        method='POST',
    )
    try:
        with urllib_request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            text = (
                data.get('candidates', [{}])[0]
                .get('content', {})
                .get('parts', [{}])[0]
                .get('text', '')
                .strip()
            )
            if text:
                cache.set(cache_key, text, timeout=600)
                return text, f'gemini:{model}'
    except (URLError, HTTPError, TimeoutError, KeyError, IndexError, ValueError):
        pass

    return _build_local_executive_summary(summary_payload), 'local-statistical-engine-fallback'


def _build_local_executive_summary(summary_payload: dict) -> str:
    critical = summary_payload.get('critical_skus', [])
    warning = summary_payload.get('warning_skus', [])
    total = summary_payload.get('total_products_analyzed', 0)

    if critical:
        sku_list = ', '.join(critical[:3])
        return (
            f"Dari {total} SKU aktif yang dianalisis, terdapat {len(critical)} SKU berstatus KRITIS "
            f"({sku_list}) yang stoknya berada di bawah waktu tunggu pemasok (lead time) dan perlu "
            f"segera dibuatkan Purchase Order. Selain itu terdapat {len(warning)} SKU berstatus WASPADA."
        )
    if warning:
        sku_list = ', '.join(warning[:3])
        return (
            f"Dari {total} SKU aktif yang dianalisis, tidak ada stok kritis. Namun terdapat "
            f"{len(warning)} SKU berstatus WASPADA ({sku_list}) yang mendekati Reorder Point."
        )
    return (
        f"Seluruh {total} SKU aktif berada pada level persediaan AMAN berdasarkan prediksi permintaan "
        f"30 hari ke depan dan waktu tunggu pemasok."
    )


def generate_ai_inventory_forecast(horizon_days: int = 30, lookback_days: int = 30) -> dict:
    """
    Menghasilkan prediksi permintaan (demand forecasting) & rekomendasi pengadaan ulang
    untuk seluruh produk aktif.
    """
    horizon_days = max(7, min(int(horizon_days), 90))
    lookback_days = max(7, min(int(lookback_days), 90))

    now = timezone.now()
    since = now - timedelta(days=lookback_days)
    products = list(Product.objects.filter(is_active=True).order_by('sku'))

    # Agregasi histori keluar (OUT) harian per produk
    daily_out_qs = (
        StockMovement.objects.filter(
            movement_type='OUT',
            movement_date__gte=since,
        )
        .annotate(day=TruncDate('movement_date'))
        .values('product_id', 'day')
        .annotate(total_qty=Sum('qty'))
        .order_by('product_id', 'day')
    )

    history_by_product: dict[int, dict] = {}
    for row in daily_out_qs:
        history_by_product.setdefault(row['product_id'], {})[row['day']] = float(row['total_qty'] or 0)

    forecasts = []
    critical_skus = []
    warning_skus = []
    total_estimated_restock_budget = Decimal('0.00')

    start_date = since.date()
    for p in products:
        day_map = history_by_product.get(p.id, {})
        active_days = len(day_map)

        if active_days >= 3:
            series = [day_map.get(start_date + timedelta(days=i), 0.0) for i in range(lookback_days)]
            wma_daily = _weighted_moving_average(series)
            slope = _linear_trend_slope(series)
            predicted_daily = max(0.0, wma_daily + (slope * 3.0))
            data_source = 'historical_stock_movements'
            confidence = min(0.95, round(0.55 + (active_days / lookback_days) * 0.40, 2))
        else:
            predicted_daily = float(p.daily_consumption_rate or Decimal('0.00'))
            slope = 0.0
            data_source = 'baseline_consumption_rate'
            confidence = 0.60 if predicted_daily > 0 else 0.35

        predicted_7d = round(predicted_daily * 7, 2)
        predicted_horizon = round(predicted_daily * horizon_days, 2)
        current_stock = float(p.current_stock)
        lead_time = int(p.lead_time_days)

        safety_stock = float(p.min_stock_level) if p.min_stock_level > 0 else round(predicted_daily * max(3, lead_time // 2), 2)
        reorder_point = round((predicted_daily * lead_time) + safety_stock, 2)
        projected_runway_days = round(current_stock / predicted_daily, 1) if predicted_daily > 0 else 999.0

        if projected_runway_days < lead_time:
            risk_level = 'CRITICAL'
            critical_skus.append(p.sku)
        elif current_stock <= reorder_point:
            risk_level = 'WARNING'
            warning_skus.append(p.sku)
        else:
            risk_level = 'SAFE'

        target_stock = predicted_horizon + safety_stock
        recommended_order_qty = max(0.0, round(target_stock - current_stock, 2))
        estimated_cost = (Decimal(str(recommended_order_qty)) * p.moving_average_hpp).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )
        total_estimated_restock_budget += estimated_cost

        trend_direction = 'UP' if slope > 0.05 else ('DOWN' if slope < -0.05 else 'STABLE')

        forecasts.append({
            'product_id': p.id,
            'sku': p.sku,
            'name': p.name,
            'brand': p.brand,
            'abc_class': p.abc_class,
            'uom': p.uom,
            'current_stock': current_stock,
            'predicted_daily_demand': round(predicted_daily, 2),
            'predicted_demand_7d': predicted_7d,
            'predicted_demand_horizon': predicted_horizon,
            'trend_direction': trend_direction,
            'lead_time_days': lead_time,
            'reorder_point': reorder_point,
            'projected_runway_days': projected_runway_days,
            'risk_level': risk_level,
            'recommended_order_qty': recommended_order_qty,
            'estimated_restock_cost': str(estimated_cost),
            'confidence_score': confidence,
            'data_source': data_source,
        })

    summary_context = {
        'total_products_analyzed': len(forecasts),
        'horizon_days': horizon_days,
        'critical_count': len(critical_skus),
        'warning_count': len(warning_skus),
        'critical_skus': critical_skus,
        'warning_skus': warning_skus,
        'total_estimated_restock_budget': str(total_estimated_restock_budget),
    }
    executive_summary, ai_provider = _generate_gemini_summary(summary_context)

    return {
        'generated_at': now.isoformat(),
        'model_method': 'Weighted Moving Average + Linear Trend Regression',
        'ai_summary_provider': ai_provider,
        'horizon_days': horizon_days,
        'lookback_days': lookback_days,
        'summary': {
            **summary_context,
            'executive_insight': executive_summary,
        },
        'forecasts': forecasts,
    }
