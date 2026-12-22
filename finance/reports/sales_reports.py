from decimal import Decimal
from typing import Dict, Any, List
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce, ExtractMonth
from django.utils import timezone
from finance.models import SalesInvoice, SalesInvoiceItem


SALES_STATUSES = ('approved', 'partially_paid', 'paid')


def sales_by_brand_and_size(year):
    return list(
        SalesInvoiceItem.objects.filter(invoice__invoice_date__year=year, invoice__status__in=SALES_STATUSES)
        .values(brand=F('product__brand'), package_size=F('product__package_size'))
        .annotate(revenue=Sum('line_total'))
        .filter(revenue__gt=0)
        .order_by('brand', 'package_size')
    )


def generate_product_sales_report(year=None) -> Dict[str, Any]:
    if year is None:
        year = timezone.now().year

    items = SalesInvoiceItem.objects.filter(
        invoice__invoice_date__year=year,
        invoice__status__in=SALES_STATUSES
    ).select_related('product')

    product_stats = {}
    for line in items:
        p = line.product
        qty = line.effective_billed_qty
        if p.id not in product_stats:
            product_stats[p.id] = {
                'sku': p.sku,
                'name': p.name,
                'brand': p.brand,
                'package_size': p.package_size,
                'uom': p.uom,
                'current_stock': p.current_stock,
                'moving_average_hpp': p.moving_average_hpp,
                'selling_price': p.selling_price,
                'qty_sold': Decimal('0.00'),
                'revenue': Decimal('0.00'),
                'cogs': Decimal('0.00'),
            }

        line_revenue = line.line_total
        line_cogs = qty * p.moving_average_hpp

        product_stats[p.id]['qty_sold'] += qty
        product_stats[p.id]['revenue'] += line_revenue
        product_stats[p.id]['cogs'] += line_cogs

    results = []
    total_revenue_all = Decimal('0.00')
    total_cogs_all = Decimal('0.00')

    for p_id, data in product_stats.items():
        gross_profit = data['revenue'] - data['cogs']
        margin_pct = (gross_profit / data['revenue'] * Decimal('100.00')) if data['revenue'] > 0 else Decimal('0.00')
        data['gross_profit'] = gross_profit
        data['margin_percentage'] = round(float(margin_pct), 2)
        total_revenue_all += data['revenue']
        total_cogs_all += data['cogs']
        results.append(data)

    results.sort(key=lambda x: x['revenue'], reverse=True)

    return {
        'year': year,
        'total_revenue': total_revenue_all,
        'total_cogs': total_cogs_all,
        'total_gross_profit': total_revenue_all - total_cogs_all,
        'products': results
    }


def generate_sales_trends(year=None) -> List[Dict[str, Any]]:
    if year is None:
        year = timezone.now().year

    month_names = [
        'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
        'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
    ]

    # Query 1: Agregasi total penjualan per bulan dalam 1 SQL query
    sales_by_month = {
        row['m']: (row['total_sales'] or Decimal('0.00'))
        for row in (
            SalesInvoice.objects.filter(
                invoice_date__year=year,
                status__in=SALES_STATUSES,
            )
            .annotate(m=ExtractMonth('invoice_date'))
            .values('m')
            .annotate(total_sales=Sum('total_amount'))
        )
    }

    # Query 2: Agregasi volume & HPP per bulan dalam 1 SQL query
    billed_qty_expr = Coalesce('qty_delivered', 'qty_ordered')
    cogs_expr = ExpressionWrapper(
        billed_qty_expr * F('product__moving_average_hpp'),
        output_field=DecimalField(max_digits=18, decimal_places=2),
    )
    items_by_month = {
        row['m']: (
            row['total_qty'] or Decimal('0.00'),
            row['total_cogs'] or Decimal('0.00'),
        )
        for row in (
            SalesInvoiceItem.objects.filter(
                invoice__invoice_date__year=year,
                invoice__status__in=SALES_STATUSES,
            )
            .annotate(m=ExtractMonth('invoice__invoice_date'))
            .values('m')
            .annotate(
                total_qty=Sum(billed_qty_expr),
                total_cogs=Sum(cogs_expr),
            )
        )
    }

    trends = []
    for m in range(1, 13):
        total_sales = sales_by_month.get(m, Decimal('0.00'))
        total_qty, cogs = items_by_month.get(m, (Decimal('0.00'), Decimal('0.00')))
        gross_profit = total_sales - cogs

        trends.append({
            'month': m,
            'month_name': month_names[m - 1],
            'period': f"{year}-{m:02d}",
            'total_sales': total_sales,
            'total_volume': total_qty,
            'total_cogs': cogs,
            'gross_profit': gross_profit
        })

    return trends
