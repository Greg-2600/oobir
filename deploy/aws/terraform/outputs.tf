output "deploy_role_arn" {
  description = "Copy to the repository variable AWS_DEPLOY_ROLE_ARN."
  value       = aws_iam_role.deploy.arn
}

output "instance_name" {
  description = "Copy to the repository variable LIGHTSAIL_INSTANCE_NAME."
  value       = aws_lightsail_instance.oobir.name
}

output "static_ip" {
  description = "Copy to the repository variable AWS_DEPLOY_HOST."
  value       = aws_lightsail_static_ip.oobir.ip_address
}

output "ssh_user" {
  description = "Copy to the repository variable AWS_SSH_USER."
  value       = aws_lightsail_instance.oobir.username
}

output "account_id" {
  description = "Account that owns the role. Not a secret, and not stored in git."
  value       = data.aws_caller_identity.current.account_id
}
