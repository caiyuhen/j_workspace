package com.clinicaltrial.ctms.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "trial")
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class Trial {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;
    
    @Column(nullable = false, unique = true)
    private String protocolId;
    
    @Column(name = "trial_name_en", nullable = false)
    private String trialNameEn;
    
    @Column(name = "trial_name_cn")
    private String trialNameCn;
    
    @Enumerated(EnumType.STRING)
    private TrialPhase phase;
    
    private String designType;
    
    @Column(name = "indication_area")
    private String indicationArea;
    
    @Column(name = "trial_type")
    private String trialType;
    
    @Column(name = "sponsor_name")
    private String sponsorName;
    
    @Column(name = "cro_name")
    private String croName;
    
    @Column(name = "start_date")
    private java.time.LocalDate startDate;
    
    @Column(name = "end_date")
    private java.time.LocalDate endDate;
    
    private String status;
    
    private java.math.BigDecimal budget;
    
    @Column(name = "actual_cost")
    private java.math.BigDecimal actualCost = java.math.BigDecimal.ZERO;
    
    @Column(name = "enrollment_target")
    private Integer enrollmentTarget;
    
    @Column(name = "enrollment_actual")
    private Integer enrollmentActual = 0;
    
    private String description;
    
    @Column(columnDefinition = "JSONB")
    private java.util.Map<String, Object> metadata;
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}