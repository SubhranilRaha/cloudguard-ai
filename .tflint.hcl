# tflint: Terraform linter (catches what `validate` doesn't: unused variables,
# missing types, deprecated syntax). Uses the built-in Terraform ruleset.
config {
  call_module_type = "local" # also lint our own modules where they are called
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}
