import calendar
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.core.management import call_command
from django.utils import timezone
from core.models import Customer, Supplier
from finance.models import AccountingPeriod
from inventory.models import Product


class Command(BaseCommand):
    help = (
        "Seed data master final produksi CV Dhana Putra Mandiri "
        "(COA, 4 grup peran kanonik, periode akuntansi bulan aktif, dan master data final tanpa transaksi dummy)."
    )

    def handle(self, *args, **options):
        self.stdout.write("=== 1. Seeding COA & 4 Grup Peran Kanonik ===")
        call_command('seed_initial_data')

        self.stdout.write("=== 2. Membuka Periode Akuntansi Bulan Berjalan ===")
        today = timezone.now().date()
        last_day = calendar.monthrange(today.year, today.month)[1]
        period_name = f"{today.year}-{today.month:02d}"
        period, created = AccountingPeriod.objects.get_or_create(
            period_name=period_name,
            defaults={
                'start_date': today.replace(day=1),
                'end_date': today.replace(day=last_day),
                'status': 'OPEN',
            },
        )
        status_label = 'Created' if created else 'Exists'
        self.stdout.write(f"  [{status_label}] Period {period.period_name} ({period.start_date} s.d. {period.end_date})")

        self.stdout.write("=== 3. Seeding Master Pemasok & Pelanggan Final ===")
        final_suppliers = [
            ('SUPP-SIMP', 'PT Salim Ivomas Pratama Tbk', 'Divisi Distribusi', '021-57958822', 30),
            ('SUPP-SMART', 'PT Sinar Mas Agro Resources & Technology Tbk', 'Divisi Distribusi', '021-50338899', 30),
            ('SUPP-WILMAR', 'PT Wilmar Nabati Indonesia', 'Divisi Distribusi', '031-3989101', 14),
        ]
        for code, name, cp, phone, term in final_suppliers:
            Supplier.objects.get_or_create(
                code=code,
                defaults={
                    'name': name,
                    'contact_person': cp,
                    'phone': phone,
                    'payment_term_days': term,
                },
            )

        final_customers = [
            ('CUST-001', 'Toko Berkah Minyak Sejahtera', 'H. Sulaiman', '0813-8899-7711', Decimal('50000000.00'), 14),
            ('CUST-002', 'Grosir Sembako Makmur Jaya', 'Bu Ratna', '0812-7766-5544', Decimal('75000000.00'), 14),
            ('CUST-003', 'Agen Minyak Sumber Rejeki', 'Pak Hendro', '0815-6655-4433', Decimal('40000000.00'), 7),
        ]
        for code, name, cp, phone, limit, term in final_customers:
            Customer.objects.get_or_create(
                code=code,
                defaults={
                    'name': name,
                    'contact_person': cp,
                    'phone': phone,
                    'credit_limit': limit,
                    'payment_term_days': term,
                },
            )

        self.stdout.write("=== 4. Seeding Katalog Produk Final (Varian Minyak Goreng) ===")
        # Sesuaikan saldo awal (current_stock) & HPP awal setelah penandatanganan Berita Acara Saldo Awal CV Dhana Putra Mandiri
        final_products = [
            ('BIM-SP-2L', 'Bimoli Spesial 2L (Dus 6 Pouch)', 'Bimoli', '2L', 'KARTON', Decimal('12.00'), Decimal('215000.00'), Decimal('245000.00'), Decimal('25.00'), Decimal('100.00')),
            ('FLM-2L', 'Filma Minyak Goreng 2L (Dus 6 Pouch)', 'Filma', '2L', 'KARTON', Decimal('12.00'), Decimal('210000.00'), Decimal('240000.00'), Decimal('20.00'), Decimal('80.00')),
            ('SNA-2L', 'Sania Royale 2L (Dus 6 Pouch)', 'Sania', '2L', 'KARTON', Decimal('12.00'), Decimal('205000.00'), Decimal('232000.00'), Decimal('15.00'), Decimal('60.00')),
            ('SNC-2L', 'SunCo Minyak Goreng 2L (Dus 6 Pouch)', 'SunCo', '2L', 'KARTON', Decimal('12.00'), Decimal('212000.00'), Decimal('242000.00'), Decimal('12.00'), Decimal('60.00')),
            ('MKT-1L', 'Minyakita 1L Bantal (Dus 12 Pouch)', 'Minyakita', '1L', 'KARTON', Decimal('12.00'), Decimal('155000.00'), Decimal('172000.00'), Decimal('35.00'), Decimal('150.00')),
            ('CUR-18L', 'Minyak Curah CP10 Jerigen 18 Liter', 'Curah CP10', '18L', 'JERIGEN', Decimal('18.00'), Decimal('265000.00'), Decimal('295000.00'), Decimal('10.00'), Decimal('40.00')),
        ]
        for sku, name, brand, size, uom, conv, hpp, price, daily_rate, init_stock in final_products:
            Product.objects.get_or_create(
                sku=sku,
                defaults={
                    'name': name,
                    'brand': brand,
                    'package_size': size,
                    'uom': uom,
                    'conversion_factor': conv,
                    'moving_average_hpp': hpp,
                    'selling_price': price,
                    'daily_consumption_rate': daily_rate,
                    'current_stock': init_stock,
                    'stock_value': init_stock * hpp,
                    'min_stock_level': daily_rate * Decimal('7.00'),
                    'lead_time_days': 7,
                    'is_active': True,
                },
            )

        self.stdout.write(self.style.SUCCESS("Data master final berhasil disiapkan!"))
