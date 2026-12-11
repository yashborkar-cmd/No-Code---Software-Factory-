package com.acme.shop;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.acme.shop.service.PricingService;
import org.junit.jupiter.api.Test;

class PricingServiceTest {
    @Test
    void appliesTax() {
        assertEquals(12.0, new PricingService().applyTax(10.0));
    }
}
