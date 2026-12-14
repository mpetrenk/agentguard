@sources("S2,S3")
permit (principal is Agent, action == Action::"book_room", resource is Room) when { principal.role == "booking_assistant" && context.employeeClasses.contains("Employee") && resource.provenAbsentClasses.contains("Boardroom") };

@sources("S2,S3")
permit (principal is Agent, action == Action::"book_room", resource is Room) when { principal.role == "booking_assistant" && context.employeeClasses.contains("Employee") && context.employeeClasses.contains("Manager") && resource in Class::"Boardroom" };