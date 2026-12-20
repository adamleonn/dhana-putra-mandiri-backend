from decimal import Decimal
from typing import Dict, List, Any
from inventory.models import Product


def calculate_abc_classification() -> Dict[str, List[Dict[str, Any]]]:
    products = list(Product.objects.filter(is_active=True))
    if not products:
        return {'A': [], 'B': [], 'C': []}

    product_values = []
    total_portfolio_value = Decimal('0.00')

    for p in products:
        val = (p.current_stock * p.moving_average_hpp).quantize(Decimal('0.01'))
        product_values.append({'product': p, 'value': val})
        total_portfolio_value += val

    product_values.sort(key=lambda x: x['value'], reverse=True)

    cumulative = Decimal('0.00')
    classified = {'A': [], 'B': [], 'C': []}

    for item in product_values:
        p = item['product']
        val = item['value']
        prev_cumulative = cumulative
        if total_portfolio_value > Decimal('0.00'):
            percentage = (val / total_portfolio_value) * Decimal('100.00')
            cumulative += percentage
        else:
            percentage = Decimal('0.00')
            cumulative = Decimal('0.00')

        if prev_cumulative < Decimal('80.00') and total_portfolio_value > Decimal('0.00'):
            new_class = 'A'
        elif prev_cumulative < Decimal('95.00') and total_portfolio_value > Decimal('0.00'):
            new_class = 'B'
        else:
            new_class = 'C'

        p.abc_class = new_class
        days = p.estimated_days_of_stock
        classified[new_class].append({
            'sku': p.sku,
            'name': p.name,
            'current_stock': p.current_stock,
            'moving_average_hpp': p.moving_average_hpp,
            'total_value': val,
            'percentage': round(float(percentage), 2),
            'cumulative_percentage': round(float(cumulative), 2),
            'abc_class': new_class,
            'estimated_runway_days': float(days),
            'lead_time_days': p.lead_time_days,
            'is_stock_below_lead_time': days < p.lead_time_days,
            'is_stock_below_28_days': days < Decimal('28.0'),
        })

    Product.objects.bulk_update([item['product'] for item in product_values], ['abc_class'])
    return classified
