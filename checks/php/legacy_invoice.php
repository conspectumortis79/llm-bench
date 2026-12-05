<?php
// altes Rechnungssystem, gewachsen ueber Jahre, bitte nicht anfassen!!!
$GLOBALS['raten'] = array('book' => 0.07, 'food' => 0.07, 'luxury' => 0.19);
$GLOBALS['versand'] = 500;
$GLOBALS['freigrenze'] = 10000;

function calculate_invoice($items, $customerType, $coupon = null)
{
    $sub = 0;
    $lines = array();
    foreach ($items as $it) {
        extract($it);
        $zeile = $qty * $unit_cents;
        $sub = $sub + $zeile;
        $tmp = array('name' => $name, 'qty' => $qty, 'line_cents' => $zeile);
        array_push($lines, $tmp);
    }
    if (count($items) == 0) {
        return array('subtotal' => 0, 'discount' => 0, 'shipping' => 0, 'tax' => 0, 'total' => 0, 'lines' => array());
    }
    $rab = 0;
    if ($customerType == 'premium') {
        $rab = $rab + (int)floor($sub * 0.05 + 0.5);
    } else {
        if ($customerType == 'vip') {
            $rab = $rab + (int)floor($sub * 0.10 + 0.5);
        } else {
            $rab = $rab + 0;
        }
    }
    if ($coupon != null) {
        if ($coupon == 'SAVE10') {
            $rab = $rab + (int)floor($sub * 0.10 + 0.5);
        } else {
            if ($coupon == 'FREESHIP') {
                $rab = $rab + 0;
            } else {
                $rab = $rab + 0;
            }
        }
    }
    $max = (int)floor($sub * 0.15 + 0.5);
    if ($rab > $max) {
        $rab = $max;
    }
    $rest = $rab;
    $taxsum = 0;
    for ($i = 0; $i < count($lines); $i++) {
        $l = $lines[$i];
        if ($i == count($lines) - 1) {
            $d = $rest;
        } else {
            $d = (int)floor($rab * ($l['line_cents'] / $sub) + 0.5);
            $rest = $rest - $d;
        }
        $net = $l['line_cents'] - $d;
        $cat = $items[$i]['category'];
        $rate = $GLOBALS['raten'][$cat];
        $t = (int)floor($net * $rate + 0.5);
        $taxsum = $taxsum + $t;
        $lines[$i]['discount_cents'] = $d;
        $lines[$i]['tax_cents'] = $t;
    }
    $netto = $sub - $rab;
    $ship = $GLOBALS['versand'];
    if ($coupon == 'FREESHIP') {
        $ship = 0;
    } else {
        if ($netto >= $GLOBALS['freigrenze']) {
            $ship = 0;
        }
    }
    $total = $netto + $ship + $taxsum;
    $out = array('subtotal' => $sub, 'discount' => $rab, 'shipping' => $ship, 'tax' => $taxsum, 'total' => $total, 'lines' => $lines);
    return $out;
}