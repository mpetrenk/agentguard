@sources("S1,S2,S3")
permit(principal, action == Action::"run_query", resource)
when { principal.role == "analyst" && resource.certified == true && resource.provenAbsentClasses.contains("PIITable") };

@sources("S4")
permit(principal, action == Action::"run_query", resource)
when { principal.role == "data_engineer" && resource.ownedBy == principal.team };

@sources("S5")
forbid(principal, action == Action::"drop_table", resource);