# CPU Image Platform

- This is an independent project in the VTuber collection. Keep its dependencies and history separate; do not change root launchers or other projects.
- Current phase: local MVP implementation authorized on 2026-12-07. Active change: `openspec/changes/cpu-image-platform`. See `docs/IMPLEMENTATION.md` for the deliberately limited single-host development stage; do not represent planned AWS services as implemented.
- Primary requirement: simple, reproducible AWS Academy Learner Lab deployment and daily operation. Inference must run on AWS CPU. No GPU, external image-generation APIs, paid subscriptions, or training in this MVP.
- The original proposal's cloud architecture is required: CloudFront/S3, CloudFront viewer HTTPS and a private ALB via VPC Origin, EC2 backend ASG across AZs, RDS MySQL, SQS/DLQ, CPU worker, separate staging/published S3, ECR and CloudWatch. Only backend may access RDS. DynamoDB/Lambda/API Gateway substitutions are withdrawn. SQLite and infra/ec2.yaml are local/development alternatives only. Use aws_deploy.py and infra/stack.json for the formal cloud path; regenerate stack.json after editing infra/build_template.py or bootstrap.py.
- Validate actual Lab permissions, budget, instance availability, course requirements, and CPU performance before committing to infrastructure. Do not assume LabRole, a region, a specific instance, or free AWS usage.
- Preserve the user's prohibition on desktop/browser control unless they explicitly authorize it. Prefer file operations, CLI, and suitable APIs. This instruction is not permission to deploy resources.
- Keep credentials, session tokens, model weights, generated images, and signed URLs out of Git and logs.
- This local folder has not been verified as a clone of the target GitHub repository. Inspect remote state before synchronization and preserve existing changes.
- Use `ui-ux-pro-max` and `frontend-design` when implementing the UI; document waiting/error states, keyboard access, responsive behavior, and performance. Ask for explicit browser-operation authorization before browser-based validation.
- Keep user-facing documentation in Traditional Chinese; retain OpenSpec structural headings and normative SHALL/MUST keywords.
