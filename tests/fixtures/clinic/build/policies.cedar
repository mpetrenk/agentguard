@sources("S1,S2")
permit(principal is Agent, action == Action::"prescribe", resource is Patient)
when {
  principal.role == "clinician" &&
  resource.attendingClinician == principal.clinicianId
};

@sources("S3")
forbid(principal is Agent, action == Action::"prescribe", resource is Patient)
when {
  context.medicationClasses.contains("Penicillin") &&
  resource.provenClasses.contains("PenicillinAllergic")
};

@sources("S4")
permit(principal is Agent, action == Action::"view_record", resource is Patient)
when {
  principal.role == "nurse"
};

@sources("S4")
forbid(principal is Agent, action == Action::"prescribe", resource is Patient)
when {
  principal.role == "nurse"
};