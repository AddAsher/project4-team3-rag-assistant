# No secret values here. The database password is only in Secrets Manager.

output "cluster_name" { value = module.eks.cluster_name }
output "database_address" { value = module.data.address }
output "documents_bucket" { value = module.storage.bucket_name }
output "registry_url" { value = module.registry.url }
