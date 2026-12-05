<?php

function invoice_check(bool $cond): void
{
    if (!$cond) {
        throw new Exception('assertion failed');
    }
}

function invoice_item(string $name, int $qty, int $cents, string $cat): array
{
    return ['name' => $name, 'qty' => $qty, 'unit_cents' => $cents, 'category' => $cat];
}

function invoice_tests(): array
{
    return [
        'regular_single' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book')], 'regular');
            invoice_check($r['subtotal'] === 1000 && $r['discount'] === 0 && $r['tax'] === 70 && $r['shipping'] === 500 && $r['total'] === 1570);
        },
        'premium' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book')], 'premium');
            invoice_check($r['discount'] === 50 && $r['tax'] === 67 && $r['total'] === 1517);
        },
        'vip_coupon_cap' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book')], 'vip', 'SAVE10');
            invoice_check($r['discount'] === 150 && $r['tax'] === 60 && $r['total'] === 1410);
        },
        'freeship_coupon' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book')], 'regular', 'FREESHIP');
            invoice_check($r['shipping'] === 0 && $r['total'] === 1070);
        },
        'free_shipping_threshold' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 10000, 'book')], 'regular');
            invoice_check($r['shipping'] === 0 && $r['tax'] === 700 && $r['total'] === 10700);
        },
        'unknown_coupon_ignored' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book')], 'regular', 'NOPE');
            invoice_check($r['discount'] === 0 && $r['total'] === 1570);
        },
        'mixed_categories' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book'), invoice_item('Ring', 1, 2000, 'luxury')], 'regular');
            invoice_check($r['tax'] === 450 && $r['total'] === 3950);
        },
        'proportional_remainder' => function () {
            $r = calculate_invoice([invoice_item('Book', 1, 1000, 'book'), invoice_item('Ring', 1, 2000, 'luxury')], 'premium');
            invoice_check($r['discount'] === 150 && $r['lines'][0]['discount_cents'] === 50 && $r['lines'][1]['discount_cents'] === 100 && $r['tax'] === 428 && $r['total'] === 3778);
        },
        'empty_items' => function () {
            $r = calculate_invoice([], 'vip', 'SAVE10');
            invoice_check($r['subtotal'] === 0 && $r['discount'] === 0 && $r['shipping'] === 0 && $r['tax'] === 0 && $r['total'] === 0 && $r['lines'] === []);
        },
        'quantity' => function () {
            $r = calculate_invoice([invoice_item('Book', 3, 333, 'book')], 'regular');
            invoice_check($r['subtotal'] === 999 && $r['tax'] === 70 && $r['total'] === 1569);
        },
        'half_up_rounding' => function () {
            $r = calculate_invoice([invoice_item('Ring', 1, 105, 'luxury')], 'premium');
            invoice_check($r['discount'] === 5 && $r['tax'] === 19 && $r['total'] === 619);
        },
        'line_structure' => function () {
            $r = calculate_invoice([invoice_item('Book', 2, 500, 'book')], 'regular');
            $l = $r['lines'][0];
            invoice_check($l['name'] === 'Book' && $l['qty'] === 2 && $l['line_cents'] === 1000 && $l['discount_cents'] === 0 && $l['tax_cents'] === 70);
        },
    ];
}
