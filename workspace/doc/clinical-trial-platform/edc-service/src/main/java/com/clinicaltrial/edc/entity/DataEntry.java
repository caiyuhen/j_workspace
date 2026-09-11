package com.clinicaltrial.edc.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "data_entry",
       uniqueConstraints = @UniqueConstraint(columnNames = {"trial_site_id", "subject_id", "crf_id", "visit_code"}))
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class DataEntry {
    @Id
    @GeneratedValue(strategy = GenerationType.UUID)
    private String id;
    
    @Column(name = "trial_site_id", nullable = false)
    private String trialSiteId;
    
    @Column(name = "subject_id", nullable = false)
    private String subjectId;
    
    @Column(name = "visit_code", nullable = false)
    private String visitCode;
    
    @ManyToOne
    @JoinColumn(name = "crf_id", nullable = false)
    private Crf crf;
    
    @Column(name = "data_value", columnDefinition = "JSONB", nullable = false)
    private java.util.Map<String, Object> dataValue;
    
    private String status = "IN_PROGRESS";
    
    @Column(name = "data_entry_user_id", nullable = false)
    private String dataEntryUserId;
    
    @Column(name = "data_entry_time")
    private LocalDateTime dataEntryTime;
    
    private LocalDateTime editTime;
    
    @Column(name = "edit_user_id")
    private String editUserId;
    
    private String editReason;
    
    @Column(name = "is_locked")
    private Boolean isLocked = false;
    
    @Column(name = "locked_by")
    private String lockedBy;
    
    @Column(name = "locked_at")
    private LocalDateTime lockedAt;
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}