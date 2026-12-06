output "eks_cluster_name" {
  value = module.eks.cluster_name
}

output "kubeconfig_command" {
  value = "aws eks update-kubeconfig --region ${var.region} --name ${module.eks.cluster_name}"
}

output "rds_endpoint" {
  value = aws_db_instance.mysql.address
}

output "database_url" {
  description = "Put this into the taskflow-secrets Secret (DATABASE_URL)"
  value       = "mysql+pymysql://taskflow:${random_password.db.result}@${aws_db_instance.mysql.address}:3306/taskflow"
  sensitive   = true
}

output "ecr_repositories" {
  value = { for k, r in aws_ecr_repository.app : k => r.repository_url }
}
