@sources("S1,S3")
permit(principal, action, resource) when { principal is Agent && action == Action::"issue_refund" && resource is Item && principal.role == "support_agent" && context.amount <= 100 && resource.purchasedBy == principal.sessionCustomer && resource in Class::"Product" };

@sources("S2,S3")
permit(principal, action, resource) when { principal is Agent && action == Action::"issue_refund" && resource is Item && principal.role == "manager" && resource.purchasedBy == principal.sessionCustomer && resource in Class::"Product" };

@sources("S4")
permit(principal, action, resource) when { principal is Agent && action == Action::"lookup_item" && resource is Item && resource.purchasedBy == principal.sessionCustomer && resource in Class::"Product" };

@sources("S5")
forbid(principal, action, resource) when { principal is Agent && action == Action::"delete_account" && resource is Customer };