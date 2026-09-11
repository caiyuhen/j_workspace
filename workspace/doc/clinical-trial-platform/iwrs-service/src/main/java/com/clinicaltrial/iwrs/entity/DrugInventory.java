package com.clinicaltrial.iwrs.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;
import java.math.BigDecimal;

@Entity
@Table(name = "drug_inventory",
       uniqueConstraints = @UniqueConstraint(columnNames = {"trial_id", "site_id", "drug_code"}))
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class DrugInventory {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;
    
    @Column(name = "trial_id", nullable = false)
    private String trialId;
    
    @Column(name = "site_id", nullable = false)
    private String siteId;
    
    @Column(name = "drug_code", nullable = false)
    private String drugCode;
    
    @Column(name = "drug_name", nullable = false)
    private String drugName;
    
    @Column(name = "batch_number")
    private String batchNumber;
    
    @Column(name = "dosage_form")
    private String dosageForm;
    
    @Column(name = "strength")
    private String strength;
    
    @Column(name = "package_size")
    private Integer packageSize;
    
    @Column(name = "unit_of_measure")
    private String unitOfMeasure;
    
    @Column(name = "quantity_on_hand")
    private Integer quantityOnHand = 0;
    
    @Column(name = "quantity_reserved")
    private Integer quantityReserved = 0;
    
    @Column(name = "quantity_available")
    private Integer quantityAvailable;
    
    @Column(name = "location_description")
    private String locationDescription;
    
    @Column(name = "storage_condition")
    private String storageCondition;
    
    @Column(name = "manufacturing_date")
    private java.time.LocalDate manufacturingDate;
    
    @Column(name = "expiry_date")
    private java.time.LocalDate expiryDate;
    
    private String status = "AVAILABLE";
    
    @Column(name = "last_stocktake_date")
    private java.time.LocalDate lastStocktakeDate;
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}