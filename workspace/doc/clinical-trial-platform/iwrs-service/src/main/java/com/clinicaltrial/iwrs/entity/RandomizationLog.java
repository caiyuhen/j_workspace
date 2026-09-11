package com.clinicaltrial.iwrs.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "randomization_log",
       uniqueConstraints = {
           @UniqueConstraint(columnNames = {"randomization_number"}),
           @UniqueConstraint(columnNames = {"trial_id", "subject_id"})
       })
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class RandomizationLog {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;
    
    @Column(name = "trial_id", nullable = false)
    private String trialId;
    
    @Column(name = "site_id", nullable = false)
    private String siteId;
    
    @Column(name = "subject_id", nullable = false)
    private String subjectId;
    
    @Column(name = "site_subject_id")
    private String siteSubjectId;
    
    @Column(name = "randomization_number", nullable = false)
    private String randomizationNumber;
    
    @Column(name = "treatment_code", nullable = false)
    private String treatmentCode;
    
    @Column(name = "treatment_arm", nullable = false)
    private String treatmentArm;
    
    @Column(name = "block_id")
    private String blockId;
    
    @Column(name = "stratification_factors", columnDefinition = "JSONB")
    private java.util.Map<String, Object> stratificationFactors;
    
    @Column(name = "randomization_date")
    private LocalDateTime randomizationDate = LocalDateTime.now();
    
    @Column(name = "randomization_method")
    private String randomizationMethod;
    
    @Column(name = "randomized_by")
    private String randomizedBy;
    
    private String status = "ACTIVE";
    
    @Column(name = "unblinding_requested")
    private Boolean unblindingRequested = false;
    
    @Column(name = "unblinding_date")
    private LocalDateTime unblindingDate;
    
    @Column(name = "unblinding_reason")
    private String unblindingReason;
    
    @Column(name = "unblinded_by")
    private String unblindedBy;
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}