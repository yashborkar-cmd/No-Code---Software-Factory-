package com.acme.shop.web;

import com.acme.shop.model.Product;
import com.acme.shop.service.PricingService;
import java.util.List;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/products")
public class ProductController {
    private final PricingService pricing;

    public ProductController(PricingService pricing) {
        this.pricing = pricing;
    }

    @GetMapping
    public List<Product> listProducts() {
        return List.of();
    }

    @GetMapping("/{id}")
    public Product getProduct(@PathVariable Long id) {
        return new Product();
    }

    @PostMapping
    public Product createProduct(@RequestBody Product product) {
        product.setPrice(pricing.applyTax(product.getPrice()));
        return product;
    }
}
