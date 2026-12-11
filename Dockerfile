# CloudGuard AI Lambda image (arm64 / Graviton, Python 3.12)
# Build: scripts/build_and_push.sh (never `docker build` without --platform linux/arm64)

# AWS's Lambda base image: includes the runtime interface client and boto3
FROM public.ecr.aws/lambda/python:3.12

# Dependencies first, so this layer is cached when only the code changes
COPY requirements-lambda.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements-lambda.txt

# Application code (src/ only: no tests, data, terraform or secrets)
COPY src/ ${LAMBDA_TASK_ROOT}/

# <file>.<function> that Lambda calls
CMD ["handler.lambda_handler"]
