# Reusable module: a Python Lambda function packaged as a zip from a source folder,
# with its own log group (fixed retention) and JSON structured logging.

# Zip the source folder; the hash changes whenever the code changes, which triggers a redeploy
data "archive_file" "package" {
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
  handler       = var.handler
  runtime       = var.runtime
  architectures = var.architectures
  timeout       = var.timeout
  memory_size   = var.memory_size

  filename         = data.archive_file.package.output_path
  source_code_hash = data.archive_file.package.output_base64sha256

  environment {
    variables = var.environment_variables
  }

  # JSON logs: every log line is a JSON object, easy to search in CloudWatch Logs Insights
  logging_config {
    log_format            = "JSON"
    log_group             = aws_cloudwatch_log_group.this.name
    application_log_level = var.log_level
    system_log_level      = "WARN"
  }

  # Make sure the log group exists before the function can write to it
  depends_on = [aws_cloudwatch_log_group.this]
}