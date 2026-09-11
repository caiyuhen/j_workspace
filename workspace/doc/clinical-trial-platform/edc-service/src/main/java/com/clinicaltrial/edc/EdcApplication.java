package com.clinicaltrial.edc;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.cloud.client.discovery.EnableDiscoveryClient;

@SpringBootApplication
@EnableDiscoveryClient
public class EdcApplication {
    public static void main(String[] args) {
        SpringApplication.run(EdcApplication.class, args);
    }
}