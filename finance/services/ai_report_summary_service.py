"""
AI Report Summary Service untuk halaman Laporan Keuangan & Penjualan.

Endpoint: GET /api/finance/reports/summary/?report=<type>&year=<YYYY>&as_of_date=<YYYY-MM-DD>
Menggunakan Google Gemini API (Free Tier via `GEMINI_API_KEY`) dengan caching 10 menit
dan fallback analitik lokal otomatis agar tidak pernah error saat presentasi/produksi.
"""

from datetime import date
from decimal import Decimal
import hashlib
import json
import os
from urllib import request as urllib_request
from urllib.error import HTTPError, URLError

from django.core.cache import cache
from django.utils import timezone


def _json_default(obj):
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    return str(obj)


def _format_rp(val) -> str:
    try:
        num = float(val or 0)
        return f"Rp {num:,.0f}".replace(',', '.')
    except (TypeError, ValueError):
        return "Rp 0"


def _build_local_summary(report_type: str, data: dict, year: int) -> tuple[str, list[str]]:
    """Fallback ringkasan analitik Bahasa Indonesia berbasis data aktual."""
    if report_type == 'sales-trends':
        trends = data.get('trends', [])
        total_sales = sum(float(t.get('total_sales') or 0) for t in trends)
        total_gp = sum(float(t.get('gross_profit') or 0) for t in trends)
        total_vol = sum(float(t.get('total_volume') or 0) for t in trends)
        margin = (total_gp / total_sales * 100) if total_sales > 0 else 0.0
        active_months = [t for t in trends if float(t.get('total_sales') or 0) > 0]
        peak = max(active_months, key=lambda x: float(x.get('total_sales') or 0)) if active_months else None
        mix = data.get('sales_mix', [])
        top_brand = max(mix, key=lambda x: float(x.get('revenue') or 0)) if mix else None

        summary = (
            f"Pada tahun {year}, total penjualan tercatat sebesar {_format_rp(total_sales)} "
            f"dengan volume {total_vol:,.0f} unit/karton dan laba kotor {_format_rp(total_gp)} "
            f"(margin {margin:.1f}%)."
        )
        points = [
            f"Total omzet {year}: {_format_rp(total_sales)} dari {len(active_months)} bulan aktif dengan total volume {total_vol:,.0f} karton.",
            f"Laba kotor mencapai {_format_rp(total_gp)} (margin kotor {margin:.1f}%).",
        ]
        if peak:
            points.append(
                f"Puncak penjualan terjadi pada bulan {peak['month_name']} sebesar {_format_rp(peak['total_sales'])}."
            )
        if top_brand:
            points.append(
                f"Kontributor terbesar adalah merek {top_brand.get('brand', '-')} ({top_brand.get('package_size', '-')}) "
                f"senilai {_format_rp(top_brand.get('revenue'))}."
            )
        return summary, points

    if report_type == 'balance-sheet':
        assets = data.get('assets', {})
        liab = data.get('liabilities', {})
        eq = data.get('equity', {})
        tot_a = assets.get('total', 0) if isinstance(assets, dict) else 0
        tot_l = liab.get('total', 0) if isinstance(liab, dict) else 0
        tot_e = eq.get('total', 0) if isinstance(eq, dict) else 0
        balanced = data.get('is_balanced', True)
        summary = (
            f"Neraca per {data.get('as_of_date', '-')} menunjukkan total aset {_format_rp(tot_a)}, "
            f"kewajiban {_format_rp(tot_l)}, dan ekuitas {_format_rp(tot_e)} "
            f"({'berimbang' if balanced else 'perlu rekonsiliasi'})."
        )
        points = [
            f"Total Aset: {_format_rp(tot_a)}.",
            f"Total Kewajiban: {_format_rp(tot_l)} | Total Ekuitas: {_format_rp(tot_e)}.",
            f"Status keseimbangan neraca: {'Seimbang (Balanced)' if balanced else 'Tidak Seimbang'}.",
        ]
        return summary, points

    if report_type == 'product-sales':
        rev = data.get('total_revenue', 0)
        gp = data.get('total_gross_profit', 0)
        prods = data.get('products', [])
        top = prods[0] if prods else None
        summary = (
            f"Laporan penjualan per produk tahun {year} mencatat total pendapatan {_format_rp(rev)} "
            f"dan laba kotor {_format_rp(gp)} dari {len(prods)} SKU aktif terjual."
        )
        points = [
            f"Total pendapatan produk: {_format_rp(rev)} dengan laba kotor {_format_rp(gp)}.",
        ]
        if top:
            points.append(
                f"Produk terlaris: {top.get('name')} dengan omzet {_format_rp(top.get('revenue'))} "
                f"(margin {top.get('margin_percentage', 0)}%)."
            )
        return summary, points

    if report_type == 'annual-report':
        s = data.get('summary', {})
        rev = s.get('total_revenue', 0)
        net = s.get('net_profit', s.get('gross_profit', 0))
        summary = (
            f"Laporan tahunan {year} mencatat total pendapatan {_format_rp(rev)} "
            f"dengan hasil laba {_format_rp(net)}."
        )
        points = [
            f"Total pendapatan tahun {year}: {_format_rp(rev)}.",
            f"Ringkasan laba bersih/kotor: {_format_rp(net)}.",
        ]
        return summary, points

    # pie-charts / brand-distribution
    tot_val = data.get('total_portfolio_value', 0)
    brands = data.get('brand_distribution', [])
    summary = (
        f"Total valuasi portofolio persediaan saat ini sebesar {_format_rp(tot_val)} "
        f"yang tersebar pada {len(brands)} merek minyak goreng."
    )
    points = [f"Total valuasi persediaan: {_format_rp(tot_val)}."]
    if brands:
        top_b = max(brands, key=lambda x: float(x.get('value') or x.get('total_value') or 0))
        points.append(f"Merek dengan porsi stok terbesar: {top_b.get('brand', top_b.get('name', '-'))}.")
    return summary, points


def _call_gemini_for_report(report_type: str, data: dict, year: int) -> tuple[str, list[str], str] | None:
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not api_key:
        return None

    model = os.getenv('GEMINI_MODEL', 'gemini-2.5-flash').strip() or 'gemini-2.5-flash'
    serialized = json.dumps(data, default=_json_default, ensure_ascii=False)
    # Potong jika terlalu panjang agar cepat & hemat token
    if len(serialized) > 6000:
        serialized = serialized[:6000]

    digest = hashlib.sha256(f"{report_type}:{year}:{serialized}".encode('utf-8')).hexdigest()[:16]
    cache_key = f"ai_report_summary:{model}:{digest}"
    cached = cache.get(cache_key)
    if cached:
        return cached['summary'], cached['points'], f"gemini:{model}:cached"

    prompt = (
        "Anda adalah analis keuangan & distribusi minyak goreng senior untuk CV Dhana Putra Mandiri. "
        f"Berdasarkan data JSON laporan '{report_type}' tahun {year} berikut, kembalikan HANYA JSON valid "
        'dengan format {"summary": "1 paragraf ringkasan eksekutif Bahasa Indonesia", '
        '"points": ["poin penting 1", "poin penting 2", "poin penting 3", "poin penting 4"]}. '
        "Gunakan angka Rupiah persis dari data, jangan mengarang angka, dan berikan 1 rekomendasi tindak lanjut.\n"
        f"DATA:\n{serialized}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {
            'temperature': 0.2,
            'maxOutputTokens': 500,
            'responseMimeType': 'application/json',
        },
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
        with urllib_request.urlopen(req, timeout=8) as resp:
            resp_json = json.loads(resp.read().decode('utf-8'))
            raw_text = (
                resp_json.get('candidates', [{}])[0]
                .get('content', {})
                .get('parts', [{}])[0]
                .get('text', '')
                .strip()
            )
            if not raw_text:
                return None
            # Bersihkan markdown fence jika ada
            if raw_text.startswith('```'):
                raw_text = raw_text.strip('`').lstrip('json').strip()
            parsed = json.loads(raw_text)
            summary = str(parsed.get('summary', '')).strip()
            points = [str(p).strip() for p in parsed.get('points', []) if str(p).strip()]
            if summary:
                cache.set(cache_key, {'summary': summary, 'points': points}, timeout=600)
                return summary, points, f"gemini:{model}"
    except (URLError, HTTPError, TimeoutError, KeyError, IndexError, ValueError, TypeError):
        return None

    return None


def generate_ai_report_summary(report_type: str, data: dict, year: int) -> dict:
    gemini_result = _call_gemini_for_report(report_type, data, year)
    if gemini_result:
        summary, points, provider = gemini_result
    else:
        summary, points = _build_local_summary(report_type, data, year)
        provider = 'local-analytical-fallback'

    return {
        'report': report_type,
        'year': year,
        'summary': summary,
        'points': points,
        'highlights': points,
        'bullets': points,
        'provider': provider,
        'generated_at': timezone.now().isoformat(),
    }
