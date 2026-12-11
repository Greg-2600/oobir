# NOT APPLIED.
# This file describes the Lightsail instance, the GitHub OIDC provider, and the
# deploy role. Nothing in CI runs terraform init, plan, or apply.
# Applying it creates a billable Lightsail instance. Read DEPLOY.md first.

data "aws_caller_identity" "current" {}

resource "aws_iam_openid_connect_provider" "github" {
  url = "https://token.actions.githubusercontent.com"

  client_id_list = ["sts.amazonaws.com"]

  # AWS still requires a thumbprint. For GitHub Actions it trusts its own CA
  # list and does not use this value for validation. Confirm the current
  # thumbprint before apply if your organization requires a recorded value.
  thumbprint_list = [
    "6938fd4d98bab03faadb97b34396831e3780aea1",
    "1c58a3a8518e8759bf075b76b750d4f2df264fcd",
  ]
}

data "aws_iam_policy_document" "github_assume" {
  statement {
    effect = "Allow"

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    actions = ["sts:AssumeRoleWithWebIdentity"]

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repository}:environment:${var.github_environment}"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name               = "oobir-github-deploy"
  assume_role_policy = data.aws_iam_policy_document.github_assume.json
}

locals {
  lightsail_iam_resource = var.lightsail_policy_scope == "star" ? "*" : aws_lightsail_instance.oobir.arn
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid    = "LightsailDeployInstance"
    effect = "Allow"
    actions = [
      "lightsail:GetInstance",
      "lightsail:GetInstanceAccessDetails",
      "lightsail:GetInstancePortStates",
      "lightsail:OpenInstancePublicPorts",
      "lightsail:CloseInstancePublicPorts",
    ]
    resources = [local.lightsail_iam_resource]
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "oobir-lightsail-deploy"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

resource "aws_lightsail_instance" "oobir" {
  name              = var.instance_name
  availability_zone = var.availability_zone
  blueprint_id      = var.blueprint_id
  bundle_id         = var.bundle_id
  ip_address_type   = "ipv4"

  tags = {
    Project = "oobir"
  }
}

resource "aws_lightsail_static_ip" "oobir" {
  name = "${var.instance_name}-ip"
}

resource "aws_lightsail_static_ip_attachment" "oobir" {
  static_ip_name = aws_lightsail_static_ip.oobir.name
  instance_name  = aws_lightsail_instance.oobir.name
}

resource "aws_lightsail_instance_public_ports" "oobir" {
  instance_name = aws_lightsail_instance.oobir.name

  port_info {
    protocol  = "tcp"
    from_port = 80
    to_port   = 80
    cidrs     = ["0.0.0.0/0"]
  }

  port_info {
    protocol  = "tcp"
    from_port = 443
    to_port   = 443
    cidrs     = ["0.0.0.0/0"]
  }
}
