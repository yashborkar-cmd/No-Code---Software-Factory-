package com.acme.shop.service;

import org.springframework.stereotype.Service;

@Service
public class PricingService {
    private static final double TAX = 0.2;

    public double applyTax(double price) {
        return Math.round(price * (1 + TAX) * 100.0) / 100.0;
    }
}
