"""All AWS IAM permissions required by CloudSense MCP tools and the dashboard collector."""

AWS_REQUIRED_PERMISSIONS = [
    # EC2
    "ec2:DescribeRegions",
    "ec2:DescribeInstances",
    # CloudWatch
    "cloudwatch:GetMetricData",
    "cloudwatch:DescribeAlarms",
    # Cost Explorer
    "ce:GetCostAndUsage",
    "ce:GetCostForecast",
    "ce:GetDimensionValues",
    "ce:GetCostCategories",
    "ce:GetAnomalies",
]

AWS_IAM_POLICY_JSON = {
    "Version": "2012-10-17",
    "Statement": [
        {
            "Sid": "CloudSenseReadOnly",
            "Effect": "Allow",
            "Action": AWS_REQUIRED_PERMISSIONS,
            "Resource": "*",
        }
    ],
}
