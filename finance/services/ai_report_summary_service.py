"""
AI Report Summary Service untuk halaman Laporan Keuangan & Penjualan.

Endpoint: GET /api/finance/reports/summary/?report=<type>&year=<YYYY>&as_of_date=<YYYY-MM-DD>
Kontrak respons sesuai komponen Frontend Next.js:
{
  "status": "ok",
  "title": "...",
  "period": "...",
  "summary": "RINGKASAN UTAMA:\n...\n\nPOIN PENTING:\n- ...\n\nREKOMENDASI:\n- ...",
  "facts": [{"text": "..."}],
  "model": "gemini-2.5-flash"
}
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


REPORT_TITLES = {
    'sales-trends': 'Tren Penjualan',
    'balance-sheet': 'Neraca Keuangan',
    'product-sales': 'Penjualan per Produk',
    'annual-report': 'Laporan Tahunan',
    'pie-charts': 'Distribusi Stok & Merek',
    'brand-distribution': 'Distribusi Stok & Merek',
}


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


def _extract_facts_and_fallback(report_type: str, data: dict, year: int) -> tuple[str, list[str], str]:
    """Ekstrak fakta terverifikasi dari data laporan + bangun ringkasan fallback terstruktur."""
    period_label = f"Tahun {year}"
    facts: list[str] = []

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

        facts.append(f"Total penjualan tahun {year}: {_format_rp(total_sales)} dari {len(active_months)} bulan aktif.")
        facts.append(f"Total volume terkirim: {total_vol:,.0f} karton/unit.")
        facts.append(f"Laba kotor akumulasi: {_format_rp(total_gp)} (margin kotor {margin:.1f}%).")
        if peak:
            facts.append(f"Puncak penjualan pada bulan {peak['month_name']}: {_format_rp(peak['total_sales'])}.")
        if top_brand:
            facts.append(
                f"Merek dominan: {top_brand.get('brand', '-')} ({top_brand.get('package_size', '-')}) "
                f"dengan omzet {_format_rp(top_brand.get('revenue'))}."
            )

        summary_text = (
            f"RINGKASAN UTAMA:\n"
            f"Pada tahun {year}, CV Dhana Putra Mandiri membukukan total penjualan sebesar {_format_rp(total_sales)} "
            f"dengan volume {total_vol:,.0f} karton dan laba kotor {_format_rp(total_gp)} (margin {margin:.1f}%).\n\n"
            f"POIN PENTING:\n"
            + "\n".join(f"- {f}" for f in facts)
            + "\n\nREKOMENDASI:\n"
            "- Jaga ketersediaan stok varian dengan kontribusi omzet terbesar agar momentum penjualan tidak terhambat.\n"
            "- Pantau margin kotor bulanan terhadap perubahan biaya angkut dan HPP pemasok."
        )
        return period_label, facts, summary_text

    if report_type == 'balance-sheet':
        as_of = data.get('as_of_date', str(year))
        period_label = f"Per {as_of}"
        assets = data.get('assets', {})
        liab = data.get('liabilities', {})
        eq = data.get('equity', {})
        tot_a = assets.get('total', 0) if isinstance(assets, dict) else 0
        tot_l = liab.get('total', 0) if isinstance(liab, dict) else 0
        tot_e = eq.get('total', 0) if isinstance(eq, dict) else 0
        balanced = data.get('is_balanced', True)

        facts = [
            f"Tanggal posisi neraca: {as_of}.",
            f"Total Aset: {_format_rp(tot_a)}.",
            f"Total Kewajiban: {_format_rp(tot_l)}.",
            f"Total Ekuitas: {_format_rp(tot_e)}.",
            f"Status keseimbangan: {'Seimbang (Balanced)' if balanced else 'Perlu Rekonsiliasi'}.",
        ]
        summary_text = (
            f"RINGKASAN UTAMA:\n"
            f"Neraca per {as_of} mencatat total aset sebesar {_format_rp(tot_a)}, kewajiban {_format_rp(tot_l)}, "
            f"dan ekuitas {_format_rp(tot_e)} dalam kondisi {'berimbang' if balanced else 'perlu rekonsiliasi'}.\n\n"
            f"POIN PENTING:\n"
            + "\n".join(f"- {f}" for f in facts)
            + "\n\nREKOMENDASI:\n"
            "- Pastikan seluruh periode akuntansi yang sudah final ditutup oleh Direktur agar saldo neraca tetap terkunci."
        )
        return period_label, facts, summary_text

    if report_type == 'product-sales':
        rev = data.get('total_revenue', 0)
        cogs = data.get('total_cogs', 0)
        gp = data.get('total_gross_profit', 0)
        prods = data.get('products', [])
        top = prods[0] if prods else None

        facts = [
            f"Total pendapatan produk {year}: {_format_rp(rev)} dari {len(prods)} SKU terjual.",
            f"Total HPP: {_format_rp(cogs)} | Total Laba Kotor: {_format_rp(gp)}.",
        ]
        if top:
            facts.append(
                f"Produk terlaris: {top.get('name')} ({top.get('sku')}) dengan pendapatan "
                f"{_format_rp(top.get('revenue'))} dan margin {top.get('margin_percentage', 0)}%."
            )
        summary_text = (
            f"RINGKASAN UTAMA:\n"
            f"Kinerja penjualan produk tahun {year} menghasilkan pendapatan {_format_rp(rev)} "
            f"dengan laba kotor {_format_rp(gp)} dari {len(prods)} SKU aktif.\n\n"
            f"POIN PENTING:\n"
            + "\n".join(f"- {f}" for f in facts)
            + "\n\nREKOMENDASI:\n"
            "- Prioritaskan pengadaan ulang pada SKU terlaris dengan perputaran tinggi."
        )
        return period_label, facts, summary_text

    if report_type == 'annual-report':
        s = data.get('summary', {})
        rev = s.get('total_revenue', 0)
        gp = s.get('gross_profit', 0)
        net = s.get('net_profit', gp)
        facts = [
            f"Total pendapatan tahun {year}: {_format_rp(rev)}.",
            f"Laba kotor tahun {year}: {_format_rp(gp)}.",
            f"Laba bersih tahun {year}: {_format_rp(net)}.",
        ]
        summary_text = (
            f"RINGKASAN UTAMA:\n"
            f"Laporan keuangan tahunan {year} menunjukkan total pendapatan {_format_rp(rev)} "
            f"dengan laba bersih {_format_rp(net)}.\n\n"
            f"POIN PENTING:\n"
            + "\n".join(f"- {f}" for f in facts)
            + "\n\nREKOMENDASI:\n"
            "- Evaluasi pos beban operasional terbesar guna menjaga rasio laba bersih pada periode berikutnya."
        )
        return period_label, facts, summary_text

    # pie-charts / brand-distribution
    tot_val = data.get('total_portfolio_value', 0)
    brands = data.get('brand_distribution', [])
    period_label = "Posisi Stok Terkini"
    facts = [
        f"Total valuasi portofolio persediaan: {_format_rp(tot_val)}.",
        f"Jumlah merek aktif terpantau: {len(brands)} merek.",
    ]
    if brands:
        top_b = max(brands, key=lambda x: float(x.get('value') or x.get('total_value') or 0))
        facts.append(f"Merek dengan porsi stok terbesar: {top_b.get('brand', top_b.get('name', '-'))}.")
    summary_text = (
        f"RINGKASAN UTAMA:\n"
        f"Total nilai persediaan gudang saat ini mencapai {_format_rp(tot_val)} yang tersebar pada {len(brands)} merek.\n\n"
        f"POIN PENTING:\n"
        + "\n".join(f"- {f}" for f in facts)
        + "\n\nREKOMENDASI:\n"
        "- Seimbangkan distribusi stok agar modal kerja tidak menumpuk pada satu varian slow-moving."
    )
    return period_label, facts, summary_text


def _call_gemini_text(report_type: str, title: str, period_label: str, facts: list[str], data: dict) -> tuple[str, str] | None:
    api_key = os.getenv('GEMINI_API_KEY', '').strip()
    if not api_key:
        return None

    model = os.getenv('GEMINI_MODEL', 'gemini-2.5-flash').strip() or 'gemini-2.5-flash'
    serialized = json.dumps(data, default=_json_default, ensure_ascii=False)
    if len(serialized) > 5000:
        serialized = serialized[:5000]

    digest = hashlib.sha256(f"{report_type}:{period_label}:{serialized}".encode('utf-8')).hexdigest()[:16]
    cache_key = f"ai_report_summary_v3:{model}:{digest}"
    cached = cache.get(cache_key)
    if cached:
        return cached, model

    prompt = (
        "Anda adalah Konsultan Keuangan Senior untuk Direksi CV Dhana Putra Mandiri (distributor minyak goreng). "
        f"Susun ringkasan eksekutif yang rapi, padat, dan profesional dalam Bahasa Indonesia baku untuk laporan "
        f"'{title}' ({period_label}) HANYA berdasarkan data berikut (dilarang mengarang angka).\n"
        "Aturan penulisan WAJIB:\n"
        "1. Gunakan format angka Indonesia yang konsisten (titik untuk ribuan, koma untuk desimal, mis. Rp 3.219.878.500 dan 9,8%).\n"
        "2. Dilarang memakai markdown bold (**), heading (#), atau menulis bagian 'Fakta terverifikasi'.\n"
        "3. Tulis HANYA tepat 3 bagian berikut:\n\n"
        "RINGKASAN EKSEKUTIF:\n"
        "<2 kalimat padat yang merangkum performa utama periode ini secara profesional>\n\n"
        "TEMUAN UTAMA:\n"
        "- <temuan kunci 1 dengan angka eksak>\n"
        "- <temuan kunci 2 dengan angka eksak>\n"
        "- <temuan kunci 3 (risiko/stok/tren) dengan angka eksak>\n\n"
        "REKOMENDASI STRATEGIS:\n"
        "- <langkah operasional konkret 1 untuk Direktur/Admin>\n"
        "- <langkah operasional konkret 2 untuk efisiensi/pengadaan>\n\n"
        f"DATA TERVERIFIKASI:\n" + "\n".join(f"- {f}" for f in facts) + f"\n\nDETAIL JSON:\n{serialized}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {
            'temperature': 0.2,
            'maxOutputTokens': 550,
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
            text = (
                resp_json.get('candidates', [{}])[0]
                .get('content', {})
                .get('parts', [{}])[0]
                .get('text', '')
                .strip()
            )
            if text:
                text = text.replace('**', '')
                # Hapus bagian duplikat jika model tetap menambahkan Fakta Terverifikasi
                for marker in ('FAKTA TERVERIFIKASI:', 'Fakta terverifikasi:', 'DATA TERVERIFIKASI:'):
                    if marker in text:
                        text = text.split(marker, 1)[0].strip()
                cache.set(cache_key, text, timeout=600)
                return text, model
    except (URLError, HTTPError, TimeoutError, KeyError, IndexError, ValueError, TypeError):
        return None

    return None


def generate_ai_report_summary(report_type: str, data: dict, year: int) -> dict:
    title = REPORT_TITLES.get(report_type, 'Laporan Keuangan')
    period_label, facts, fallback_summary = _extract_facts_and_fallback(report_type, data, year)

    gemini_res = _call_gemini_text(report_type, title, period_label, facts, data)
    if gemini_res:
        summary_text, _ = gemini_res
    else:
        summary_text = fallback_summary

    return {
        'status': 'ok',
        'report': report_type,
        'title': title,
        'period': period_label,
        'year': year,
        'summary': summary_text,
        'facts': [{'text': f} for f in facts],
        'model': '',
        'generated_at': timezone.now().isoformat(),
    }
