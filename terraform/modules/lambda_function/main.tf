# Reusable module: a Python Lambda function, packaged either as a container image
# (set image_uri) or as a zip of a source folder (set source_dir), with its own
# log group (fixed retention) and JSON structured logging.

locals {
  is_image = var.image_uri != null
}

# Zip packaging only: the hash changes whenever the code changes, which triggers a redeploy
data "archive_file" "package" {
  count = local.is_image ? 0 : 1

  type        = "zip"
  source_dir  = var.source_dir
  output_path = "${path.root}/build/${var.function_name}.zip" # build/ is in .gitignore
  excludes    = ["__pycache__"]
}

# Create the log group ourselves so we control retention (Lambda's default is "never expire")
resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.function_name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name = var.function_name
  role          = var.role_arn
  package_type  = local.is_image ? "Image" : "Zip"
  architectures = var.architectures # must match the image's platform (arm64)
  timeout       = var.timeout
  memory_size   = var.memory_size

  # Image: the image's CMD sets the handler and the base image sets the runtime
  image_uri = var.image_uri

  # Same image, different entry point (e.g. slack_actions.lambda_handler)
  dynamic "image_config" {
    for_each = local.is_image && var.image_command != null ? [1] : []
    content {
      command = var.image_command
    }
  }

  # Zip: handler, runtime and the zip itself
  handler          = local.is_image ? null : var.handler
  runtime          = local.is_image ? null : var.runtime
  filename         = local.is_image ? null : data.archive_file.package[0].output_path
  source_code_hash = local.is_image ? null : data.archive_file.package[0].output_base64sha256

  environment {
    variables = var.environment_variables
  }

  # JSON logs: every log line is a JSON object, easy to search in CloudWatch Logs Insights
  logging_config {
    log_format            = "JSON"
    log_group             = aws_cloudwatch_log_group.this.name
    application_log_level = var.log_level
    system_log_level      = var.system_log_level # INFO keeps platform.report: duration, memory, cold-start init
  }

  # Make sure the log group exists before the function can write to it
  depends_on = [aws_cloudwatch_log_group.this]
}
