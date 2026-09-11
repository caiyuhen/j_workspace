package com.clinicaltrial.edc.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;
import java.util.List;

@Entity
@Table(name = "crf")
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class Crf {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;
    
    @Column(name = "crf_code", nullable = false, unique = true)
    private String crfCode;
    
    @Column(name = "crf_name", nullable = false)
    private String crfName;
    
    @Column(name = "crf_name_cn")
    private String crfNameCn;
    
    @Column(name = "protocol_id", nullable = false)
    private String protocolId;
    
    @Column(name = "form_type")
    private String formType;
    
    private String version = "1.0";
    
    private String status = "DRAFT";
    
    @Column(name = "display_order")
    private Integer displayOrder = 0;
    
    @Column(name = "is_active")
    private Boolean isActive = true;
    
    @Column(name = "schema_config", columnDefinition = "JSONB")
    private java.util.Map<String, Object> schemaConfig;
    
    @Column(name = "validation_rules", columnDefinition = "JSONB")
    private java.util.List<java.util.Map<String, Object>> validationRules;
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}