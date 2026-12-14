@sources("S5")
forbid (principal, action == Action::"lend_book", resource) when { resource in Class::"ReferenceBook" };

@sources("S2,S5")
permit (principal is Agent, action == Action::"lend_book", resource is Book) when { (principal.role == "librarian" || principal.role == "assistant") && resource.provenAbsentClasses.contains("ReferenceBook") && resource.provenAbsentClasses.contains("RareBook") };

@sources("S3,S4,S5")
permit (principal is Agent, action == Action::"lend_book", resource is Book) when { principal.role == "librarian" && resource in Class::"RareBook" && resource.provenAbsentClasses.contains("ReferenceBook") && context.memberClasses.contains("Faculty") };