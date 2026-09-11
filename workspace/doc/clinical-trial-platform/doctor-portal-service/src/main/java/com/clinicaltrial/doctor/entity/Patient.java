package com.clinicaltrial.doctor.entity;

import jakarta.persistence.*;
import lombok.*;
import java.time.LocalDateTime;

@Entity
@Table(name = "patient")
@Data
@NoArgsConstructor
@AllArgsConstructor
@Builder
public class Patient {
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
    
    @Column(name = "patient_name")
    private String patientName;
    
    @Column(name = "gender")
    private String gender;
    
    @Column(name = "date_of_birth")
    private LocalDateTime dateOfBirth;
    
    @Column(name = "height")
    private Double height;
    
    @Column(name = "weight")
    private Double weight;
    
    @Column(name = "bmi")
    private Double bmi;
    
    @Column(name = "blood_type")
    private String bloodType;
    
    @Column(name = "contact_phone")
    private String contactPhone;
    
    @Column(name = "contact_email")
    private String contactEmail;
    
    @Column(name = "address")
    private String address;
    
    private String status = "ENROLLED";
    
    private LocalDateTime createdAt;
    private LocalDateTime updatedAt;
}