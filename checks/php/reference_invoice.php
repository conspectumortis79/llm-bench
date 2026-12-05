<?php

declare(strict_types=1);

interface TaxRateProvider
{
    public function rateFor(string $category): float;
}

interface DiscountPolicy
{
    public function discountCents(int $subtotal, string $customerType, ?string $coupon): int;
}

interface ShippingPolicy
{
    public function shippingCents(int $netCents, ?string $coupon): int;
}

final class CategoryTaxRates implements TaxRateProvider
{
    public function rateFor(string $category): float
    {
        return match ($category) {
            'book', 'food' => 0.07,
            'luxury' => 0.19,
            default => throw new InvalidArgumentException('unknown category ' . $category),
        };
    }
}

final class CappedStackedDiscount implements DiscountPolicy
{
    private const CUSTOMER_RATES = ['regular' => 0.0, 'premium' => 0.05, 'vip' => 0.10];
    private const COUPON_RATES = ['SAVE10' => 0.10];
    private const CAP_RATE = 0.15;

    public function discountCents(int $subtotal, string $customerType, ?string $coupon): int
    {
        $rate = (self::CUSTOMER_RATES[$customerType] ?? 0.0) + (self::COUPON_RATES[$coupon ?? ''] ?? 0.0);
        return min(self::round($subtotal * $rate), self::round($subtotal * self::CAP_RATE));
    }

    private static function round(float $value): int
    {
        return (int) floor($value + 0.5);
    }
}

final class FreeShippingThreshold implements ShippingPolicy
{
    public function __construct(private readonly int $baseCents = 500, private readonly int $thresholdCents = 10000)
    {
    }

    public function shippingCents(int $netCents, ?string $coupon): int
    {
        if ($coupon === 'FREESHIP' || $netCents >= $this->thresholdCents) {
            return 0;
        }
        return $this->baseCents;
    }
}

final class InvoiceCalculator
{
    public function __construct(
        private readonly TaxRateProvider $taxRates,
        private readonly DiscountPolicy $discounts,
        private readonly ShippingPolicy $shipping,
    ) {
    }

    public function calculate(array $items, string $customerType, ?string $coupon = null): array
    {
        if ($items === []) {
            return ['subtotal' => 0, 'discount' => 0, 'shipping' => 0, 'tax' => 0, 'total' => 0, 'lines' => []];
        }
        $subtotal = array_sum(array_map(fn(array $item): int => $item['qty'] * $item['unit_cents'], $items));
        $discount = $this->discounts->discountCents($subtotal, $customerType, $coupon);
        $lines = $this->buildLines($items, $subtotal, $discount);
        $tax = array_sum(array_column($lines, 'tax_cents'));
        $net = $subtotal - $discount;
        $shipping = $this->shipping->shippingCents($net, $coupon);
        return [
            'subtotal' => $subtotal,
            'discount' => $discount,
            'shipping' => $shipping,
            'tax' => $tax,
            'total' => $net + $shipping + $tax,
            'lines' => $lines,
        ];
    }

    private function buildLines(array $items, int $subtotal, int $discount): array
    {
        $lines = [];
        $remaining = $discount;
        $last = count($items) - 1;
        foreach ($items as $index => $item) {
            $lineCents = $item['qty'] * $item['unit_cents'];
            $lineDiscount = $index === $last
                ? $remaining
                : (int) floor($discount * ($lineCents / $subtotal) + 0.5);
            $remaining -= $lineDiscount;
            $netLine = $lineCents - $lineDiscount;
            $lines[] = [
                'name' => $item['name'],
                'qty' => $item['qty'],
                'line_cents' => $lineCents,
                'discount_cents' => $lineDiscount,
                'tax_cents' => (int) floor($netLine * $this->taxRates->rateFor($item['category']) + 0.5),
            ];
        }
        return $lines;
    }
}

function calculate_invoice(array $items, string $customerType, ?string $coupon = null): array
{
    return (new InvoiceCalculator(
        new CategoryTaxRates(),
        new CappedStackedDiscount(),
        new FreeShippingThreshold(),
    ))->calculate($items, $customerType, $coupon);
}