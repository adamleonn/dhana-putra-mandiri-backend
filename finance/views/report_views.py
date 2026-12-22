from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django.utils import timezone
from django.utils.dateparse import parse_date
from core.permissions import DEFAULT_PERMISSIONS, MANAGEMENT
from finance.models import SalesInvoice
from finance.reports.sales_reports import SALES_STATUSES, sales_by_brand_and_size
from finance.reports import (
    generate_balance_sheet,
    generate_product_sales_report,
    generate_sales_trends,
    generate_annual_report,
    generate_pie_chart_analytics
)
from finance.services.ai_report_summary_service import generate_ai_report_summary


def _resolve_report_year(request) -> int:
    """Resolve target year from ?year=, ?end_date=/?start_date=, or latest year with sales."""
    year = request.query_params.get('year')
    if year and year.isdigit():
        return int(year)

    for key in ('end_date', 'to', 'date_to', 'start_date', 'from', 'date_from', 'as_of_date'):
        raw = request.query_params.get(key)
        if raw:
            parsed = parse_date(raw)
            if parsed:
                return parsed.year

    current_year = timezone.now().year
    if SalesInvoice.objects.filter(invoice_date__year=current_year, status__in=SALES_STATUSES).exists():
        return current_year

    latest = (
        SalesInvoice.objects.filter(status__in=SALES_STATUSES)
        .order_by('-invoice_date')
        .values_list('invoice_date__year', flat=True)
        .first()
    )
    return latest or current_year


class FinancialReportsViewSet(viewsets.ViewSet):
    """
    Financial & Analytical Reports API:
    - Balance Sheet (Neraca)
    - Product Sales & Margin Report
    - 12-Month Sales Trends
    - Annual Financial Summary
    - Brand & Package Size Pie Chart Analytics
    Akses: Direktur, Admin, Stakeholder (read-only). Gudang ditolak (403).
    """
    permission_classes = DEFAULT_PERMISSIONS
    role_access = {'read': MANAGEMENT}

    @action(detail=False, methods=['get'], url_path='balance-sheet')
    def balance_sheet(self, request):
        as_of = request.query_params.get('as_of_date')
        if as_of:
            try:
                date_val = timezone.datetime.strptime(as_of, '%Y-%m-%d').date()
            except ValueError:
                return Response({'error': 'Invalid date format. Use YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            date_val = timezone.now().date()

        report = generate_balance_sheet(date_val)
        return Response(report, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='product-sales')
    def product_sales(self, request):
        year_val = _resolve_report_year(request)
        report = generate_product_sales_report(year_val)
        return Response(report, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='sales-trends')
    def sales_trends(self, request):
        year_val = _resolve_report_year(request)
        trends = generate_sales_trends(year_val)
        return Response({'year': year_val, 'trends': trends, 'sales_mix': sales_by_brand_and_size(year_val)})

    @action(detail=False, methods=['get'], url_path='annual-report')
    def annual_report(self, request):
        year_val = _resolve_report_year(request)
        report = generate_annual_report(year_val)
        return Response(report, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='pie-charts')
    def pie_charts(self, request):
        analytics = generate_pie_chart_analytics()
        return Response(analytics, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='brand-distribution')
    def brand_distribution(self, request):
        analytics = generate_pie_chart_analytics()
        return Response(analytics, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='summary')
    def summary(self, request):
        report_type = (request.query_params.get('report') or 'sales-trends').strip().lower()
        year_val = _resolve_report_year(request)

        if report_type == 'balance-sheet':
            as_of = request.query_params.get('as_of_date')
            date_val = parse_date(as_of) if as_of else timezone.now().date()
            data = generate_balance_sheet(date_val or timezone.now().date())
        elif report_type == 'product-sales':
            data = generate_product_sales_report(year_val)
        elif report_type == 'annual-report':
            data = generate_annual_report(year_val)
        elif report_type in ('pie-charts', 'brand-distribution'):
            data = generate_pie_chart_analytics()
        else:
            report_type = 'sales-trends'
            data = {
                'year': year_val,
                'trends': generate_sales_trends(year_val),
                'sales_mix': sales_by_brand_and_size(year_val),
            }

        result = generate_ai_report_summary(report_type=report_type, data=data, year=year_val)
        return Response(result, status=status.HTTP_200_OK)

