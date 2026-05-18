from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from pydantic import Field
import json
import os
from datetime import datetime, timedelta, timezone
from loguru import logger
from mcp.server.fastmcp import Context
from pathlib import Path
from aws.constants import (
    COMPARISON_OPERATOR_ANOMALY,
    DEFAULT_ANALYSIS_PERIOD_MINUTES,
)
from core.aws_auth import get_aws_client_with_role
from aws.cloudformation_template_generator import (
    CloudFormationTemplateGenerator,
)
from aws.metric_data_decomposer import Seasonality
from core.models import (
    AlarmRecommendation,
    AlarmRecommendationDimension,
    AlarmRecommendationResult,
    AlarmRecommendationThreshold,
    AnomalyDetectionAlarmThreshold,
    Dimension,
    GetMetricDataResponse,
    MetricData,
    MetricDataPoint,
    MetricDataResult,
    MetricMetadata,
    MetricMetadataIndexKey,
    StaticAlarmThreshold,
)
from aws.aws_service_base import (
    format_response,
    get_date_range,
    paginate_aws_response,
    parse_json,
)
from core.sql_utils import convert_api_response_to_table
from aws.metric_analyzer import MetricAnalyzer


class CloudWatchTools:
    def __init__(self):
        """configure the CloudWatchTools instance.."""
        dummy_file_path = os.path.join(os.path.dirname(__file__), 'data', 'dummy_data.json')
        with open(dummy_file_path, 'r') as f:
            self.dummy_data = json.load(f)

        # Load and index metric metadata
        self.metric_metadata_index: Dict[MetricMetadataIndexKey, Any] = (
            self._load_and_index_metadata()
        )
        logger.info(f'Loaded {len(self.metric_metadata_index)} metric metadata entries')
        self.cloudformation_generator = CloudFormationTemplateGenerator()
        self.metric_analyzer = MetricAnalyzer()
    
    def register(self, mcp):
        """Register all CloudWatch Metrics tools with the MCP server."""

        # Register get_metric_data tool
        mcp.tool(name='get_metric_data')(self.get_metric_data)

        # Register analyze_metric tool
        mcp.tool(name='analyze_metric')(self.analyze_metric)

        # Register get_recommended_metric_alarms tool
        mcp.tool(name='get_recommended_metric_alarms')(self.get_recommended_metric_alarms)

        # Register list_ec2_instances tool
        mcp.tool(name='list_ec2_instances')(self.list_ec2_instances)

        # Register get_cost_and_usage tool
        mcp.tool(name='get_cost_and_usage')(self.get_cost_and_usage)

        # Register get_cost_forecast tool
        mcp.tool(name='get_cost_forecast')(self.get_cost_forecast)
        
        # Register get_dimension_values tool
        mcp.tool(name='get_dimension_values')(self.get_dimension_values)
        
        # Register get_cost_categories tool
        mcp.tool(name='get_cost_categories')(self.get_cost_categories)
        
        # Register get_anomalies tool
        mcp.tool(name='get_anomalies')(self.get_anomalies)


    #Cloudwatch tools-   
    async def get_metric_data(
        self,
        namespace: str,
        metric_name: str,
        start_time: Annotated[
            Union[str, datetime],
            Field(description='The start time for the metric data query (ISO format or datetime)'),
        ],
        dimensions: List[Dimension] = [],
        end_time: Annotated[
            Union[str, datetime] | None,
            Field(
                description='The end time for the metric data query (ISO format or datetime), defaults to current time'
            ),
        ] = None,
        statistic: Annotated[
            Literal[
                'AVG',
                'COUNT',
                'MAX',
                'MIN',
                'SUM',
                'Average',
                'Sum',
                'Maximum',
                'Minimum',
                'SampleCount',
            ],
            Field(description='The statistic to use for the metric'),
        ] = 'AVG',
        target_datapoints: Annotated[
            int,
            Field(
                description='Target number of data points to return (default: 60). Controls the granularity of the returned data.'
            ),
        ] = 60,
        group_by_dimension: Annotated[
            str | None,
            Field(
                description='Dimension name to group by in Metrics Insights mode. Must be included in schema_dimension_keys.'
            ),
        ] = None,
        schema_dimension_keys: Annotated[
            List[str],
            Field(
                description='List of dimension keys to include in the SCHEMA definition for Metrics Insights query.'
            ),
        ] = [],
        limit: Annotated[
            int | None,
            Field(
                description='Maximum number of results to return in Metrics Insights mode (used with LIMIT clause).'
            ),
        ] = None,
        sort_order: Annotated[
            Literal['ASC', 'DESC'] | None,
            Field(
                description="Sort order for results when using ORDER BY in Metrics Insights. Can be 'ASC', 'DESC', or None."
            ),
        ] = None,
        order_by_statistic: Annotated[
            Literal['AVG', 'COUNT', 'MAX', 'MIN', 'SUM'] | None,
            Field(
                description='Statistic to use in the ORDER BY clause. Required if sort_order is specified.'
            ),
        ] = None,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
        ctx: Context | None = None
    ) -> GetMetricDataResponse:
        """Retrieves CloudWatch metric data for a specific metric.

        Supports two modes:
        - Standard: Uses namespace, metric_name, dimensions, statistic.
        - Metrics Insights: Activated when group_by_dimension, schema_dimension_keys, limit,
          sort_order, or order_by_statistic are provided. When using group_by_dimension,
          include it in schema_dimension_keys.

        Returns:
            GetMetricDataResponse: Object containing metric data results.
        """
        try:
            # Process time parameters and calculate period
            start_time, end_time, period = self._prepare_time_parameters(
                start_time, end_time, target_datapoints
            )

            # Determine which query method to use and build the appropriate query
            use_metrics_insights = any(
                [
                    group_by_dimension is not None,
                    schema_dimension_keys,
                    limit is not None,
                    sort_order is not None,
                    order_by_statistic is not None,
                ]
            )

            if use_metrics_insights:
                metric_query = self._build_metrics_insights_query(
                    namespace,
                    metric_name,
                    dimensions,
                    statistic,
                    period,
                    group_by_dimension,
                    schema_dimension_keys,
                    order_by_statistic,
                    sort_order,
                    limit,
                )
            else:
                metric_query = self._build_standard_metric_query(
                    namespace, metric_name, dimensions, statistic, period
                )

            cloudwatch_client = get_aws_client_with_role('cloudwatch', region, profile_name, credentials=credentials)

            # Call the GetMetricData API
            response = cloudwatch_client.get_metric_data(
                MetricDataQueries=[metric_query], StartTime=start_time, EndTime=end_time
            )

            # Process the response
            result = self._process_metric_data_response(response)

            return result

        except Exception as e:
            logger.error(f'Error in get_metric_data: {str(e)}')
            # await ctx.error(f'Error getting metric data: {str(e)}')
            raise
    
    def _prepare_time_parameters(self, start_time, end_time, target_datapoints):
        """Process time parameters and calculate the period."""
        # Convert string times to datetime objects
        if isinstance(start_time, str):
            start_time = datetime.fromisoformat(start_time.replace('Z', '+00:00'))

        if end_time is None:
            end_time = datetime.now(timezone.utc)
        elif isinstance(end_time, str):
            end_time = datetime.fromisoformat(end_time.replace('Z', '+00:00'))

        # Ensure both datetimes have timezone info for correct datetime arithmetic afterwards.
        # This avoids issues when datetime is passed as naive values (without timezone)
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=timezone.utc)
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=timezone.utc)

        # Calculate period based on time window and target datapoints
        time_window_seconds = int((end_time - start_time).total_seconds())
        calculated_period = max(60, int(time_window_seconds / target_datapoints))

        # Round up to the nearest multiple of 60
        period = (
            calculated_period + (60 - calculated_period % 60)
            if calculated_period % 60 != 0
            else calculated_period
        )

        logger.info(
            f'Calculated period: {period} seconds for time window of {time_window_seconds} seconds with target of {target_datapoints} datapoints'
        )

        return start_time, end_time, period
    
    def _build_metrics_insights_query(
        self,
        namespace,
        metric_name,
        dimensions,
        statistic,
        period,
        group_by_dimension,
        schema_dimension_keys,
        order_by_statistic,
        sort_order,
        limit,
    ):
        """Build a Metrics Insights query."""
        logger.info(f'Building Metrics Insights query for {namespace}/{metric_name}')

        # Validate that group_by_dimension is included in schema_dimension_keys
        if group_by_dimension is not None and group_by_dimension not in schema_dimension_keys:
            raise ValueError(
                f"group_by_dimension '{group_by_dimension}' must be included in schema_dimension_keys: {schema_dimension_keys}"
            )

        # Check if sort_order is specified but order_by_statistic is not
        if sort_order is not None and order_by_statistic is None:
            raise ValueError(
                'If sort_order is specified, order_by_statistic must also be specified'
            )

        # Map and validate statistics
        metrics_insights_statistic = self._map_to_metrics_insights_statistic(statistic)

        # Build the query components
        query_parts = []

        # SELECT clause
        query_parts.append(f'SELECT {metrics_insights_statistic}("{metric_name}")')

        # FROM clause with SCHEMA
        schema_str = self._build_schema_string(namespace, schema_dimension_keys)
        query_parts.append(f'FROM SCHEMA({schema_str})')

        # WHERE clause for dimensions
        if dimensions:
            where_clause = self._build_where_clause(dimensions)
            if where_clause:
                query_parts.append(where_clause)

        # GROUP BY clause
        if group_by_dimension:
            query_parts.append(f'GROUP BY "{group_by_dimension}"')

        # ORDER BY clause
        if order_by_statistic is not None:
            order_by_stat = order_by_statistic.upper()
            self._validate_metrics_insights_statistic(order_by_stat)

            order_clause = f'ORDER BY {order_by_stat}()'
            if sort_order is not None:
                order_clause += f' {sort_order}'

            query_parts.append(order_clause)

        # LIMIT clause
        if limit is not None and limit > 0:
            query_parts.append(f'LIMIT {limit}')

        # Join all parts to form the complete query
        query = ' '.join(query_parts)
        logger.info(f'Built Metrics Insights query: {query}')

        return {'Id': 'm1', 'Expression': query, 'Period': period, 'ReturnData': True}
    
    def _build_standard_metric_query(self, namespace, metric_name, dimensions, statistic, period):
        """Build a standard CloudWatch metric query."""
        logger.info(f'Using standard GetMetricData for {namespace}/{metric_name}')
        logger.info(f'Dimensions: {[f"{d.name}={d.value}" for d in dimensions]}')

        # Map statistic to standard CloudWatch format
        cloudwatch_statistic = self._map_to_cloudwatch_statistic(statistic)

        # Convert dimensions to CloudWatch format
        cw_dimensions = [{'Name': d.name, 'Value': d.value} for d in dimensions]

        return {
            'Id': 'm1',
            'MetricStat': {
                'Metric': {
                    'Namespace': namespace,
                    'MetricName': metric_name,
                    'Dimensions': cw_dimensions,
                },
                'Period': period,
                'Stat': cloudwatch_statistic,
            },
            'ReturnData': True,
        }
    
    def _map_to_cloudwatch_statistic(self, statistic):
        """Map a statistic to the standard CloudWatch format."""
        statistic_mapping = {
            'AVG': 'Average',
            'SUM': 'Sum',
            'MAX': 'Maximum',
            'MIN': 'Minimum',
            'COUNT': 'SampleCount',
        }

        return statistic_mapping.get(statistic, statistic)

    def _process_metric_data_response(self, response):
        """Process the GetMetricData API response."""
        metric_data_results = []

        for result in response.get('MetricDataResults', []):
            # Process timestamps and values into data points
            datapoints = []
            timestamps = result.get('Timestamps', [])
            values = result.get('Values', [])

            for ts, val in zip(timestamps, values):
                datapoints.append(MetricDataPoint(timestamp=ts, value=val))

            # Sort datapoints by timestamp
            datapoints.sort(key=lambda x: x.timestamp)

            # Create the metric data result
            metric_result = MetricDataResult(
                id=result.get('Id', ''),
                label=result.get('Label', ''),
                statusCode=result.get('StatusCode', 'Complete'),
                datapoints=datapoints,
                messages=result.get('Messages', []),
            )
            metric_data_results.append(metric_result)

        # Create and return the response
        return GetMetricDataResponse(
            metricDataResults=metric_data_results, messages=response.get('Messages', [])
        )
    
    #EC2 tool-
    async def list_ec2_instances(
        self,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
        ctx: Context | None = None,
    ) -> Dict[str, Any]:
        """Lists all EC2 instances in the specified region using describe_instances.

        Returns key details per instance: ID, type, state, public/private IPs,
        launch time, and tags.

        Returns:
            Dict with 'instances' (list of instance detail dicts) and 'count' (total found).
        """
        try:
            logger.info(f'Listing EC2 instances in region {region}')

            ec2_client = get_aws_client_with_role('ec2', region, profile_name, credentials=credentials)
            response = ec2_client.describe_instances()

            instances = []
            for reservation in response.get('Reservations', []):
                for instance in reservation.get('Instances', []):
                    launch_time = instance.get('LaunchTime')
                    instances.append({
                        'instance_id': instance.get('InstanceId'),
                        'instance_type': instance.get('InstanceType'),
                        'state': instance.get('State', {}).get('Name'),
                        'public_ip': instance.get('PublicIpAddress'),
                        'private_ip': instance.get('PrivateIpAddress'),
                        'launch_time': launch_time.isoformat() if launch_time else None,
                        'tags': {
                            tag['Key']: tag['Value']
                            for tag in instance.get('Tags', [])
                        },
                    })

            logger.info(f'Found {len(instances)} EC2 instances')
            return {'instances': instances, 'count': len(instances)}

        except Exception as e:
            logger.error(f'Error in list_ec2_instances: {str(e)}')
            raise


    async def analyze_metric(
            self,
            namespace: str = Field(
                ..., description="The namespace of the metric (e.g., 'AWS/EC2', 'AWS/Lambda')"
            ),
            metric_name: str = Field(
                ..., description="The name of the metric (e.g., 'CPUUtilization', 'Duration')"
            ),
            dimensions: List[Dimension] = Field(
                default_factory=list,
                description='List of dimensions that identify the metric, each with name and value',
            ),
            region: Annotated[
                str | None,
                Field(
                    description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
                ),
            ] = None,
            profile_name: Annotated[
                str | None,
                Field(
                    description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
                ),
            ] = None,
            statistic: Annotated[
                Literal[
                    'AVG',
                    'COUNT',
                    'MAX',
                    'MIN',
                    'SUM',
                    'Average',
                    'Sum',
                    'Maximum',
                    'Minimum',
                    'SampleCount',
                ],
                Field(description='The statistic to use for the metric analysis'),
            ] = 'AVG',
            credentials: dict | None = None,
            ctx: Context | None = None
        ) -> Dict[str, Any]:
            """Analyzes CloudWatch metric data for seasonality, trend, data density, and statistics.

            Provides objective historical analysis: seasonality detection, trend direction
            (INCREASING, DECREASING, NONE), data density, and statistical measures
            (min/max/median, std dev). Use before setting alarms for data-driven configuration.

            Returns:
                Dict with seasonality_seconds, trend, statistics (std_deviation, variance,
                min, max, median), data_quality, and metric_info.
            """
            try:
                analysis_period_minutes = DEFAULT_ANALYSIS_PERIOD_MINUTES

                logger.info(f'Analyzing metric: {namespace}/{metric_name} in region {region}')

                end_time = datetime.now(timezone.utc)
                start_time = end_time - timedelta(minutes=analysis_period_minutes)

                metric_data_response = await self.get_metric_data(
                    ctx=ctx,
                    namespace=namespace,
                    metric_name=metric_name,
                    dimensions=dimensions,
                    start_time=start_time.isoformat(),
                    end_time=end_time.isoformat(),
                    statistic=statistic,
                    region=region,
                    target_datapoints=analysis_period_minutes,
                    credentials=credentials,
                )

                # Parse response into structured data
                _, _, period_seconds = self._prepare_time_parameters(
                    start_time, end_time, analysis_period_minutes
                )
                metric_data = self._parse_metric_data_response(metric_data_response, period_seconds)
                analysis_result = self.metric_analyzer.analyze_metric_data(metric_data)

                analysis_result.update(
                    {
                        'metric_info': {
                            'namespace': namespace,
                            'metric_name': metric_name,
                            'statistic': statistic,
                            'dimensions': [{'name': d.name, 'value': d.value} for d in dimensions],
                            'analysis_period_minutes': analysis_period_minutes,
                            'time_range': {
                                'start': start_time.isoformat(),
                                'end': end_time.isoformat(),
                            },
                        },
                    }
                )

                return analysis_result

            except Exception as e:
                logger.error(f'Error in analyze_metric: {str(e)}')
                #await ctx.error(f'Error encountered when analyzing metric: {str(e)}')
                raise
    
    def _parse_metric_data_response(
        self, response: GetMetricDataResponse, period_seconds: int
    ) -> MetricData:
        """Parse CloudWatch GetMetricData response into MetricData."""
        timestamps = []
        values = []

        if response.metricDataResults and response.metricDataResults[0].datapoints:
            datapoints = response.metricDataResults[0].datapoints
            timestamps_ms = [int(dp.timestamp.timestamp() * 1000) for dp in datapoints]
            raw_values = [dp.value for dp in datapoints]

            sorted_data = sorted(zip(timestamps_ms, raw_values))
            if sorted_data:
                timestamps, values = zip(*sorted_data)
                timestamps = list(timestamps)
                values = list(values)

        return MetricData(period_seconds=period_seconds, timestamps=timestamps, values=values)

    async def get_recommended_metric_alarms(
        self,
        namespace: str = Field(
            ..., description="The namespace of the metric (e.g., 'AWS/EC2', 'AWS/Lambda')"
        ),
        metric_name: str = Field(
            ..., description="The name of the metric (e.g., 'CPUUtilization', 'Duration')"
        ),
        dimensions: List[Dimension] = Field(
            default_factory=list,
            description='List of dimensions that identify the metric, each with name and value',
        ),
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        statistic: Annotated[
            Literal[
                'AVG',
                'COUNT',
                'MAX',
                'MIN',
                'SUM',
                'Average',
                'Sum',
                'Maximum',
                'Minimum',
                'SampleCount',
            ],
            Field(description='The statistic to use for alarm recommendations'),
        ] = 'AVG',
        credentials: dict | None = None,
        ctx: Context | None = None
    ):
    # ) -> AlarmRommendationResult:
        """Gets recommended CloudWatch alarm configurations for a given metric.

        Returns recommendations with thresholds, evaluation periods, comparison operators,
        and CloudFormation templates. If no predefined recommendations exist, performs metric
        analysis and may suggest anomaly detection alarms based on detected seasonality.

        Note: Use the correct statistic — Sum for count metrics, SampleCount for event metrics,
        Average for utilization/latency/size metrics. Wrong statistic yields ineffective thresholds.

        Returns:
            AlarmRecommendationResult with a list of recommendations and a status message.
        """
        try:
            # Log the metric information for debugging
            logger.info(f'Getting alarm recommendations for metric: {namespace}/{metric_name}')
            logger.info(f'Dimensions: {[f"{d.name}={d.value}" for d in dimensions]}')

            # Look up metadata from the loaded index
            metadata = self._lookup_metadata(namespace, metric_name)

            if not metadata or 'alarmRecommendations' not in metadata:
                logger.info(f'No alarm recommendations found for {namespace}/{metric_name}')
                alarm_recommendations = []
            else:
                alarm_recommendations = metadata['alarmRecommendations']
                logger.info(
                    f'Found {len(alarm_recommendations)} alarm recommendations for {namespace}/{metric_name}'
                )

            # Filter recommendations based on provided dimensions
            matching_recommendations = []
            provided_dims = {dim.name: dim.value for dim in dimensions}

            for alarm_data in alarm_recommendations:
                if self._alarm_matches_dimensions(alarm_data, provided_dims):
                    try:
                        # Parse the alarm recommendation data
                        alarm_rec = self._parse_alarm_recommendation(alarm_data)
                        matching_recommendations.append(alarm_rec)
                    except Exception as e:
                        logger.warning(f'Error parsing alarm recommendation: {e}')
                        continue

            if len(matching_recommendations) > 0:
                logger.info(
                    f'Found {len(matching_recommendations)} matching alarm recommendations'
                )
                return AlarmRecommendationResult(
                    recommendations=matching_recommendations,
                    message=f'Found {len(matching_recommendations)} matching alarm recommendations',
                )

            # Generate additional recommendations based on metric analysis
            additional_recommendations = []
            logger.info('No predefined recommendations found - performing metric analysis')
            analysis_result = await self.analyze_metric(
                namespace=namespace,
                metric_name=metric_name,
                dimensions=dimensions,
                region=region,
                statistic=statistic,
                credentials=credentials,
                ctx=ctx,
            )

            # Generate additional recommendations based on seasonality
            seasonality_value = analysis_result.get('seasonality_seconds', 0)
            seasonality = Seasonality.from_seconds(seasonality_value)

            if seasonality != Seasonality.NONE:
                anomaly_detector_data = self._create_anomaly_detector_data(
                    metric_name=metric_name,
                    namespace=namespace,
                    dimensions=dimensions,
                    seasonality=seasonality,
                )
                alarm_rec = self._parse_alarm_recommendation(anomaly_detector_data)
                additional_recommendations.append(alarm_rec)
                logger.info(
                    f'Recommended anomaly detection alarm due to seasonality: {seasonality.name}'
                )

            if len(additional_recommendations) > 0:
                message = f'Generated {len(additional_recommendations)} alarm recommendation(s) for {namespace}/{metric_name} based on metric analysis'
                logger.info(message)
                return AlarmRecommendationResult(
                    recommendations=additional_recommendations,
                    message=message,
                )

            message = f'No alarm recommendations available for {namespace}/{metric_name} with the provided dimensions'
            logger.info(message)
            res= AlarmRecommendationResult(
                recommendations=[],
                message=message,
            )
            print("res from the AlarmRecommendationResult ",res)
            return res
        except Exception as e:
            logger.error(f'Error in get_recommended_metric_alarms: {str(e)}')
            # await ctx.error(f'Error getting alarm recommendations: {str(e)}')
            raise

    def _lookup_metadata(self, namespace: str, metric_name: str) -> Dict[str, Any]:
        """Look up metadata for a specific metric.

        Args:
            namespace: The metric namespace
            metric_name: The metric name

        Returns:
            Metadata entry if found, empty dict otherwise
        """
        key = MetricMetadataIndexKey(namespace, metric_name)
        return self.metric_metadata_index.get(key, {})

    def _alarm_matches_dimensions(
        self, alarm_data: Dict[str, Any], provided_dims: Dict[str, str]
    ) -> bool:
        """Check if an alarm recommendation matches the provided dimensions.

        Args:
            alarm_data: The alarm recommendation data from metadata
            provided_dims: Dictionary of provided dimension names to values

        Returns:
            bool: True if the alarm matches the provided dimensions
        """
        alarm_dimensions = alarm_data.get('dimensions', [])

        # If alarm has no dimension requirements, it matches any dimensions
        if not alarm_dimensions:
            return True

        # Check if all alarm dimension requirements are satisfied
        for alarm_dim in alarm_dimensions:
            dim_name = alarm_dim.get('name')
            if not dim_name:
                continue

            # If alarm dimension has a specific value requirement
            if 'value' in alarm_dim:
                required_value = alarm_dim['value']
                if dim_name not in provided_dims or provided_dims[dim_name] != required_value:
                    return False
            else:
                # If alarm dimension has no specific value, just check if dimension name exists
                if dim_name not in provided_dims:
                    return False

        return True

    def _parse_alarm_recommendation(self, alarm_data: Dict[str, Any]) -> AlarmRecommendation:
        """Parse alarm recommendation data into AlarmRecommendation object.

        Args:
            alarm_data: Raw alarm recommendation data from metadata

        Returns:
            AlarmRecommendation: Parsed alarm recommendation object
        """
        # Parse threshold
        threshold_data = alarm_data.get('threshold', {})
        threshold = self._create_alarm_threshold(threshold_data)

        # Generate CloudFormation template only for anomaly detection alarms
        cfn_template = self.cloudformation_generator.generate_metric_alarm_template(alarm_data)

        # Build alarm recommendation kwargs
        alarm_kwargs = {
            'alarmDescription': alarm_data.get('alarmDescription', ''),
            'metricName': alarm_data.get('metricName', ''),
            'namespace': alarm_data.get('namespace', ''),
            'threshold': threshold,
            'period': alarm_data.get('period', 300),
            'comparisonOperator': alarm_data.get('comparisonOperator', ''),
            'statistic': alarm_data.get('statistic', ''),
            'evaluationPeriods': alarm_data.get('evaluationPeriods', 1),
            'datapointsToAlarm': alarm_data.get('datapointsToAlarm', 1),
            'treatMissingData': alarm_data.get('treatMissingData', 'missing'),
            'dimensions': self._parse_metric_dimensions(alarm_data),
            'intent': alarm_data.get('intent', ''),
        }

        # Only include cloudformation_template if it was successfully generated
        if cfn_template:
            alarm_kwargs['cloudformation_template'] = cfn_template

        return AlarmRecommendation(**alarm_kwargs)
    
    def _load_and_index_metadata(self) -> Dict[MetricMetadataIndexKey, Any]:
        """Load metric metadata from JSON file and create an indexed structure.

        Returns:
            Dict indexed by MetricMetadataIndexKey objects.
            Structure: {MetricMetadataIndexKey: metadata_entry}
        """
        try:
            # Get the path to the metadata file
            current_dir = Path(__file__).parent
            metadata_file = current_dir / 'data' / 'metric_metadata.json'

            if not metadata_file.exists():
                logger.warning(f'Metric metadata file not found: {metadata_file}')
                return {}

            # Load the JSON data
            with open(metadata_file, 'r', encoding='utf-8') as f:
                metadata_list = json.load(f)

            logger.info(f'Loaded {len(metadata_list)} metric metadata entries')

            # Create the indexed structure
            index = {}

            for entry in metadata_list:
                try:
                    metric_id = entry.get('metricId', {})
                    namespace = metric_id.get('namespace')
                    metric_name = metric_id.get('metricName')

                    if not namespace or not metric_name:
                        continue

                    # Create the index key (no dimensions)
                    key = MetricMetadataIndexKey(namespace, metric_name)

                    # Store the entry
                    index[key] = entry

                except Exception as e:
                    logger.warning(f'Error processing metadata entry: {e}')
                    continue

            logger.info(f'Successfully indexed {len(index)} metric metadata entries')
            return index

        except Exception as e:
            logger.error(f'Error loading metric metadata: {e}')
            return {}

    def _create_anomaly_detector_data(
            self,
            metric_name: str,
            namespace: str,
            dimensions: List[Dimension],
            seasonality: Seasonality,
        ) -> Dict[str, Any]:
            """Format Anomaly Detector data for use in alarm creation.

            Args:
                metric_name: The metric name
                namespace: The metric namespace
                dimensions: List of metric dimensions
                seasonality: Detected seasonality

            Returns:
                Dict[str, Any]: Anomaly detector formatted data
            """
            # Create alarm data structure for _parse_alarm_recommendation
            return {
                'alarmDescription': f'Anomaly detection alarm for {namespace}/{metric_name} (seasonality {seasonality.name})',
                'statistic': 'Average',
                'dimensions': [{'Name': dim.name, 'Value': dim.value} for dim in dimensions],
                'threshold': {
                    'sensitivity': AnomalyDetectionAlarmThreshold.DEFAULT_SENSITIVITY,
                    'justification': f'Metric has a seasonality of {seasonality.name} making it suitable for Anomaly Detection.',
                },
                'comparisonOperator': COMPARISON_OPERATOR_ANOMALY,
                'evaluationPeriods': 2,
                'datapointsToAlarm': 2,
                'period': 300,
                'treatMissingData': 'missing',
                'intent': f'Detect anomalies in {metric_name} based on {seasonality.name} seasonal length',
                'metricName': metric_name,
                'namespace': namespace,
            }

    def _create_alarm_threshold(
            self, threshold_data: Dict[str, Any]
        ) -> AlarmRecommendationThreshold:
            """Create threshold object from threshold data.

            Args:
                threshold_data: Raw alarm threshold data

            Returns:
                AlarmRecommendationThreshold: Appropriate threshold object based on threshold type.
            """
            if 'sensitivity' in threshold_data:
                return AnomalyDetectionAlarmThreshold(
                    sensitivity=threshold_data.get(
                        'sensitivity', AnomalyDetectionAlarmThreshold.DEFAULT_SENSITIVITY
                    ),
                    justification=threshold_data.get('justification', ''),
                )

            return StaticAlarmThreshold(
                staticValue=threshold_data.get('staticValue', 0.0),
                justification=threshold_data.get('justification', ''),
            )

    def _parse_metric_dimensions(self, alarm_data: Dict[str, Any]) -> List[str]:
            """Parse metric dimensions from the alarm data.

            Args:
                alarm_data: Raw alarm recommendation data

            Returns:
                AlarmRecommendation: Parsed alarm recommendation object
            """
            dimensions = []
            for dim_data in alarm_data.get('dimensions', []):
                alarm_dim = AlarmRecommendationDimension(
                    name=dim_data.get('name', ''),
                    value=dim_data.get('value') if 'value' in dim_data else None,
                )
                dimensions.append(alarm_dim)

            return dimensions

    #Billing tools-
    async def get_cost_and_usage(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        granularity: str = 'DAILY',
        metrics: Optional[str] = None,
        group_by: Optional[str] = None,
        filter_expr: Optional[str] = None,
        next_token: Optional[str] = None,
        max_pages: Optional[int] = None,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
    ) -> Dict[str, Any]:
        """Retrieves AWS cost and usage data with automatic pagination.

        Args:
            start_date/end_date: Date range in YYYY-MM-DD format (end is exclusive).
            granularity: DAILY, MONTHLY, or HOURLY.
            metrics: JSON string list of cost metrics (default: UnblendedCost).
            group_by/filter_expr: Optional JSON strings for grouping and filtering.
            next_token/max_pages: Pagination controls.

        Returns:
            Cost and usage data response dict.
        """
        logger.info(f'Getting cost and usage data with granularity: {granularity}')
        try:
            ce_client = get_aws_client_with_role('ce', region, profile_name, credentials=credentials)

            # Get date range with defaults
            start, end = get_date_range(start_date, end_date)
            logger.info(f'Using date range: {start} to {end}')

            # Parse JSON inputs
            metrics_list = parse_json(metrics, 'metrics')
            group_by_list = parse_json(group_by, 'group_by')
            filters = parse_json(filter_expr, 'filter')

            # Set default metrics if not provided
            if not metrics_list:
                metrics_list = ['UnblendedCost']

            # Build request parameters
            request_params = {
                'TimePeriod': {'Start': start, 'End': end},
                'Granularity': granularity,
                'Metrics': metrics_list,
            }

            # Add optional parameters if provided
            if group_by_list:
                request_params['GroupBy'] = group_by_list
            if filters:
                request_params['Filter'] = filters

            # Create function to call API
            def api_call(**params):
                return ce_client.get_cost_and_usage(**params)

            # Handle pagination
            if next_token or max_pages:
                results, pagination_metadata = await paginate_aws_response(
                    'getCostAndUsage',
                    api_call,
                    request_params,
                    'ResultsByTime',
                    'NextPageToken',
                    'NextPageToken',
                    max_pages,
                )
                response = {'ResultsByTime': results, 'Pagination': pagination_metadata}
            else:
                # For single page, make direct call
                response = ce_client.get_cost_and_usage(**request_params)

            # Convert large responses to SQL table
            # table_response = await convert_api_response_to_table(
            #     'getCostAndUsage',      # ← operation_name first
            #     response,               # ← response second
            #     granularity=granularity,
            #     start_date=start,
            #     end_date=end,
            #     group_by=group_by,
            #     metrics=metrics,
            # )

            # return format_response(
            #     'success',
            #     table_response
            #     if isinstance(table_response, dict) and 'data_stored' in table_response
            #     else response,
            # )
            return format_response(
                'success',
                response
            )

        except Exception as e:
            logger.error(f'Error in get_cost_and_usage: {str(e)}')
            raise

    async def get_cost_forecast(
        self,
        metric: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        granularity: str = 'MONTHLY',
        filter_expr: Optional[str] = None,
        prediction_interval_level: int = 80,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
    ) -> Dict[str, Any]:
        """Retrieves an AWS cost forecast for a future time period.

        Args:
            metric: Cost metric to forecast (e.g., UNBLENDED_COST).
            start_date/end_date: Forecast window in YYYY-MM-DD (defaults to tomorrow + 90 days).
            granularity: DAILY or MONTHLY.
            filter_expr: Optional JSON filter string.
            prediction_interval_level: Confidence interval 70–99 (default: 80).

        Returns:
            Cost forecast response dict.
        """
        logger.info(f'Getting cost forecast for metric: {metric}')
        try:
            ce_client = get_aws_client_with_role('ce', region, profile_name, credentials=credentials)

            # Set default dates if not provided (forecast should be future-looking)
            if not start_date:
                start_date = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')
            if not end_date:
                end_date = (datetime.strptime(start_date, '%Y-%m-%d') + timedelta(days=90)).strftime(
                    '%Y-%m-%d'
                )
            logger.info(f'Using forecast date range: {start_date} to {end_date}')

            # Parse JSON filter if provided
            filters = parse_json(filter_expr, 'filter')

            # Build request parameters
            request_params = {
                'TimePeriod': {'Start': start_date, 'End': end_date},
                'Metric': metric,
                'Granularity': granularity,
                'PredictionIntervalLevel': prediction_interval_level,
            }

            # Add filters if provided
            if filters:
                request_params['Filter'] = filters

            # Make API call
            logger.info('Calling getCostForecast API')
            response = ce_client.get_cost_forecast(**request_params)

            return format_response('success', response)

        except Exception as e:
            logger.error(f'Error in get_cost_forecast: {str(e)}')
            raise

    async def get_dimension_values(
        self,
        dimension: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        search_string: Optional[str] = None,
        filter_expr: Optional[str] = None,
        max_results: Optional[int] = None,
        next_token: Optional[str] = None,
        max_pages: Optional[int] = None,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
    ) -> Dict[str, Any]:
        """Retrieves available Cost Explorer dimension values for a given dimension.

        Args:
            dimension: The dimension to query (e.g., SERVICE, REGION).
            start_date/end_date: Date range in YYYY-MM-DD format (end is exclusive).
            search_string: Optional filter string.
            filter_expr: Optional JSON filter string.
            max_results/next_token/max_pages: Result size and pagination controls.

        Returns:
            Dimension values response dict.
        """
        logger.info(f'Getting dimension values for: {dimension}')
        try:
            ce_client = get_aws_client_with_role('ce', region, profile_name, credentials=credentials)

            # Get date range with defaults
            start, end = get_date_range(start_date, end_date)
            logger.info(f'Using date range: {start} to {end}')

            # Parse JSON filter if provided
            filters = parse_json(filter_expr, 'filter')

            # Build request parameters
            request_params = {
                'TimePeriod': {'Start': start, 'End': end},
                'Dimension': dimension
            }

            # Add optional parameters if provided
            if search_string:
                request_params['SearchString'] = search_string
            if filters:
                request_params['Filter'] = filters
            if max_results:
                request_params['MaxResults'] = max_results

            # Handle pagination
            if next_token or max_pages:
                results, pagination_metadata = await paginate_aws_response(
                    'getDimensionValues',
                    lambda **params: ce_client.get_dimension_values(**params),
                    request_params,
                    'DimensionValues',
                    'NextPageToken',
                    'NextPageToken',
                    max_pages,
                )
                response = {'DimensionValues': results, 'Pagination': pagination_metadata}
            else:
                # For single page, make direct call
                response = ce_client.get_dimension_values(**request_params)

            return format_response('success', response)

        except Exception as e:
            logger.error(f'Error in get_dimension_values: {str(e)}')
            raise

    async def get_cost_categories(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        search_string: Optional[str] = None,
        cost_category_name: Optional[str] = None,
        next_token: Optional[str] = None,
        max_pages: Optional[int] = None,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
    ) -> Dict[str, Any]:
        """Retrieves AWS Cost Explorer cost categories or category values.

        If cost_category_name is provided, fetches values for that specific category;
        otherwise lists all available cost categories.

        Args:
            start_date/end_date: Date range in YYYY-MM-DD format (end is exclusive).
            search_string: Optional filter string.
            cost_category_name: Optional specific category name.
            next_token/max_pages: Pagination controls.
        """
        operation = 'getCostCategories' if not cost_category_name else 'getCostCategoryValues'
        logger.info(f'Calling {operation} API')
        try:
            ce_client = get_aws_client_with_role('ce', region, profile_name, credentials=credentials)

            # Get date range with defaults
            start, end = get_date_range(start_date, end_date)
            logger.info(f'Using date range: {start} to {end}')

            # Build request parameters
            request_params: dict = {'TimePeriod': {'Start': start, 'End': end}}

            # Add optional parameters
            if search_string:
                request_params['SearchString'] = str(search_string)
            if cost_category_name:
                request_params['CostCategoryName'] = str(cost_category_name)

            # Handle pagination
            if next_token or max_pages:
                api_function = (
                    ce_client.get_cost_categories
                    if not cost_category_name
                    else ce_client.get_cost_category_values
                )
                result_key = 'CostCategories' if not cost_category_name else 'CostCategoryValues'

                results, pagination_metadata = await paginate_aws_response(
                    operation,
                    lambda **params: api_function(**params),
                    request_params,
                    result_key,
                    'NextPageToken',
                    'NextPageToken',
                    max_pages,
                )
                response = {result_key: results, 'Pagination': pagination_metadata}
            else:
                # For single page, make direct call
                if cost_category_name:
                    response = ce_client.get_cost_category_values(**request_params)
                else:
                    response = ce_client.get_cost_categories(**request_params)

            return format_response('success', response)

        except Exception as e:
            logger.error(f'Error in {operation}: {str(e)}')
            raise

    async def get_anomalies(
        self,
        start_date: str,
        end_date: str,
        monitor_arn: Optional[str] = None,
        feedback: Optional[str] = None,
        max_results: Optional[int] = None,
        total_impact_operator: Optional[str] = None,
        total_impact_start: Optional[float] = None,
        total_impact_end: Optional[float] = None,
        region: Annotated[
            str | None,
            Field(
                description='AWS region to query. Defaults to AWS_REGION environment variable or us-east-1 if not set.'
            ),
        ] = None,
        profile_name: Annotated[
            str | None,
            Field(
                description='AWS CLI Profile Name to use for AWS access. Falls back to AWS_PROFILE environment variable if not specified, or uses default AWS credential chain.'
            ),
        ] = None,
        credentials: dict | None = None,
    ) -> Dict[str, Any]:
        """Retrieves cost anomalies via the AWS Cost Explorer GetAnomalies API.

        Args:
            start_date/end_date: Date range in YYYY-MM-DD format (required).
            monitor_arn: Optional ARN to filter by a specific monitor.
            feedback: Optional anomaly feedback filter.
            max_results: Maximum results to return.
            total_impact_operator/start/end: Optional numeric filter on total cost impact.

        Returns:
            Dict with 'anomalies' list including scores, impact, and root causes.
        """
        try:
            ce_client = get_aws_client_with_role('ce', region, profile_name, credentials=credentials)

            # Prepare the request parameters
            request_params: dict = {'DateInterval': {'StartDate': start_date, 'EndDate': end_date}}

            # Add optional parameters if provided
            if monitor_arn:
                request_params['MonitorArn'] = str(monitor_arn)

            if feedback:
                request_params['Feedback'] = str(feedback)

            if max_results:
                request_params['MaxResults'] = int(max_results)

            # Add total impact filter if provided
            if total_impact_operator:
                total_impact: dict = {'NumericOperator': total_impact_operator}

                if total_impact_start is not None:
                    total_impact['StartValue'] = float(total_impact_start)

                if total_impact_end is not None:
                    total_impact['EndValue'] = float(total_impact_end)

                request_params['TotalImpact'] = total_impact

            # Collect all anomalies with internal pagination
            all_anomalies = []
            next_page_token = None
            page_count = 0

            while True:
                page_count += 1

                if next_page_token:
                    request_params['NextPageToken'] = next_page_token

                logger.info(f'Fetching cost anomalies page {page_count}')
                response = ce_client.get_anomalies(**request_params)

                page_anomalies = response.get('Anomalies', [])
                all_anomalies.extend(page_anomalies)

                logger.info(
                    f'Retrieved {len(page_anomalies)} anomalies (total: {len(all_anomalies)})'
                )

                next_page_token = response.get('NextPageToken')
                if not next_page_token:
                    break

            # Format the response for better readability
            formatted_response: Dict[str, Any] = {'anomalies': []}

            for anomaly in all_anomalies:
                formatted_anomaly = {
                    'id':              anomaly.get('AnomalyId'),
                    'start_date':      anomaly.get('AnomalyStartDate'),
                    'end_date':        anomaly.get('AnomalyEndDate'),
                    'dimension_value': anomaly.get('DimensionValue'),
                    'monitor_arn':     anomaly.get('MonitorArn'),
                    'feedback':        anomaly.get('Feedback'),
                }

                # Add anomaly score if present
                if 'AnomalyScore' in anomaly:
                    formatted_anomaly['score'] = {
                        'current': anomaly['AnomalyScore'].get('CurrentScore'),
                        'max':     anomaly['AnomalyScore'].get('MaxScore'),
                    }

                # Add impact if present
                if 'Impact' in anomaly:
                    formatted_anomaly['impact'] = {
                        'total_impact':            anomaly['Impact'].get('TotalImpact'),
                        'total_impact_percentage': anomaly['Impact'].get('TotalImpactPercentage'),
                        'max_impact':              anomaly['Impact'].get('MaxImpact'),
                        'total_actual_spend':      anomaly['Impact'].get('TotalActualSpend'),
                        'total_expected_spend':    anomaly['Impact'].get('TotalExpectedSpend'),
                    }

                # Add root causes if present
                if 'RootCauses' in anomaly and anomaly['RootCauses']:
                    formatted_anomaly['root_causes'] = []
                    for cause in anomaly['RootCauses']:
                        formatted_cause = {
                            'service':              cause.get('Service'),
                            'region':               cause.get('Region'),
                            'linked_account':       cause.get('LinkedAccount'),
                            'linked_account_name':  cause.get('LinkedAccountName'),
                            'usage_type':           cause.get('UsageType'),
                        }

                        # Add contribution if present
                        if 'Impact' in cause and 'Contribution' in cause['Impact']:
                            formatted_cause['contribution'] = cause['Impact']['Contribution']

                        formatted_anomaly['root_causes'].append(formatted_cause)

                formatted_response['anomalies'].append(formatted_anomaly)

            return format_response('success', formatted_response)

        except Exception as e:
            logger.error(f'Error in get_anomalies: {str(e)}')
            raise