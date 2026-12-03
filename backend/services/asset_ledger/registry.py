"""Versioned fixed workbook-to-ledger mapping."""
from __future__ import annotations

import re
import unicodedata

REGISTRY_VERSION = 5


def _fields(value: str) -> tuple[tuple[str, str], ...]:
    return tuple(tuple(part.split("=", 1)) for part in value.split(";")) if value else ()


TABLES = {
    "system_profile": {"table": "asset_system_profiles", "label": "系统基本资料", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "系统信息", "section": "system", "fields": _fields("系统名称=system_name;所属域=business_domain;系统等级=system_level;使用状态=usage_status;环境=environment;系统概述=system_overview;前台访问地址/域名=frontend_url;控制台地址=console_url;备注=remarks"), "keys": ("system_name",)},
    "system_operations": {"table": "asset_system_operations", "label": "运维层级资料", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "系统信息", "section": "operations", "fields": _fields("层级=operation_level;转维情况=handover_status;主管&部门-科室=department_owner;厂商名-负责人&电话&邮箱=vendor_contact;运维一线负责人=first_line_owner;运维二线负责人=second_line_owner;备注=remarks"), "keys": ("operation_level", "department_owner")},
    "asset_overview": {"table": "asset_inventory_overviews", "label": "设备清单总览", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "设备清单总览", "fields": _fields("序号=sequence_no;主机名=host_name;所在清单=inventory_name;用途=purpose;设备=device;分区=partition_name;配置=configuration;备注=remarks"), "keys": ("sequence_no", "host_name")},
    "physical_host": {"table": "asset_physical_hosts", "label": "物理主机清单", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "物理主机清单", "fields": _fields("主机名=host_name;物理机=physical_machine;主机类型=host_type;交维情况=handover_status;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内置盘（GB）=internal_disk_gb;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;网卡 （块）=nic_count;HBA卡 （块）=hba_count;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;机柜位置=cabinet_location;序列号=serial_number;注意事项=notes;目前存在的问题=current_issues"), "keys": ("host_name", "business_ipv4")},
    "cloud_host": {"table": "asset_cloud_hosts", "label": "云主机清单", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "云主机清单", "fields": _fields("名称=host_name;主机类型=host_type;交维情况=handover_status;规格=specification;块存储=block_storage;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes"), "keys": ("host_name", "business_ipv4")},
    "database_server": {"table": "asset_database_servers", "label": "数据库及特殊服务器", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "数据库及特殊服务器", "fields": _fields("名称=server_name;主机类型=host_type;规格=specification;VIP=vip;业务网IPV4=business_ipv4;承载网IP=bearer_network_ip;端口=service_port;实例名=instance_name;字符集=charset;登录端口=login_port;版本号=version_text;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes;目前存在的问题=current_issues"), "keys": ("server_name", "business_ipv4", "instance_name")},
    "filesystem_plan": {"table": "asset_filesystem_plans", "label": "文件系统规划", "domains": ("B", "M", "S", "S-OS"), "workbook": "assets_or_devices", "sheet": "文件系统规划", "fields": _fields("主机名/主机组=host_or_group;挂载点&目录=mount_path;是否镜像=is_mirrored;是否共享=is_shared;外置存储=external_storage;容量(GB)=capacity_gb;用途说明=purpose;所属vg=volume_group;lv名称=logical_volume_name;备注=remarks"), "keys": ("host_or_group", "mount_path")},
    "user_plan": {"table": "asset_user_plans", "label": "用户规划", "domains": ("B", "M", "S", "S-OS"), "workbook": "assets_or_devices", "sheet": "用户规划", "fields": _fields("主机名/主机组=host_or_group;帐号名=account_name;用户ID=user_id_text;主组名=primary_group;组ID=group_id_text;关联组=associated_groups;路径目录=home_path;用途=purpose"), "keys": ("host_or_group", "account_name")},
    "middleware": {"table": "asset_middlewares", "label": "中间件清单", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "中间件清单", "fields": _fields("中间件名称=middleware_name;版本=version_text;功能点=function_point;端口=listen_port;JDK版本=jdk_version;启动命令=start_command;停止命令=stop_command;中间件路径=middleware_path;日志路径=log_path;服务器=server_name"), "keys": ("server_name", "middleware_name", "listen_port")},
    "network_mapping": {"table": "asset_network_mappings", "label": "网络映射关系", "domains": ("B", "M", "S", "S-OS"), "workbook": "assets_or_devices", "sheet": "网络映射关系", "fields": _fields("IP网段=ip_network;MDCN网映射地址=mdcn_mapping_address"), "keys": ("ip_network", "mdcn_mapping_address")},
    "database_source": {"table": "asset_database_sources", "label": "数据库源清单", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "数据库源清单", "fields": _fields("模块名=module_name;服务器=server_name;数据库用户=database_user;处理人=handler;数据源配置文件位置=data_source_config_path"), "keys": ("module_name", "server_name", "database_user")},
    "certificate": {"table": "asset_certificates", "label": "证书清单", "domains": ("B", "M", "S"), "workbook": "assets", "sheet": "证书清单", "fields": _fields("序号=sequence_no;域名=domain_name;证书类型=certificate_type;部署组件=deployed_component;服务器=server_name;证书文件路径=certificate_file_path;私钥文件路径=private_key_file_path;颁发机构=issuer;签发日期=issue_date;到期日期=expiry_date;剩余天数=remaining_days;续期方式=renewal_method;续期负责人=renewal_owner;备注=remarks"), "keys": ("domain_name", "server_name", "certificate_file_path")},
    "interface": {"table": "asset_interfaces", "label": "接口信息", "domains": ("B", "M", "S"), "workbook": "interfaces", "sheet": "接口信息", "fields": _fields("序号=sequence_no;接口名称=interface_name;接口类型=interface_type;接口用途=interface_purpose;提供方=provider;使用方=consumer;URL/地址=url_or_address;请求方法=request_method;输入参数（选填）=input_parameters;输出参数（选填）=output_parameters"), "keys": ("interface_name", "provider", "consumer")},
    "k8s_service": {"table": "asset_k8s_services", "label": "容器K8S资产清单", "domains": ("B", "M", "S"), "workbook": "k8s", "sheet": "容器K8S资产清单", "fields": _fields("=category;集群名称=cluster_name;命名空间=namespace_name;服务名称=service_name;是否启用=enabled_status;映射端口=mapped_port;内存最大配额(G)=memory_limit_g;内存请求配额(G)=memory_request_g;CPU最大配额(m)=cpu_limit_m;CPU请求配额(m)=cpu_request_m;功能用途=purpose;所属域=business_domain;负责人=owner;镜像名称=image_name;镜像仓库=image_registry;部署方式=deployment_method;副本数量=replica_count;镜像版本=image_version;上线时间=online_at"), "keys": ("cluster_name", "namespace_name", "service_name")},
    "os_device": {"table": "asset_os_devices", "label": "交维设备清单", "domains": ("S-OS",), "workbook": "devices", "sheet": "交维设备清单", "fields": _fields("资源池=resource_pool;主机名=pod_name;应用模块=application_module;故障影响模块=outage_impact_modules;业务部门=business_department;业务系统名称=business_system_name;设备类型=device_type;操作系统类型及版本=os_type_version;OS维保厂商=os_maintenance_vendor;OS维保厂商\n(联系人/电话)=os_vendor_contact;OS维保到期时间=os_maintenance_end_at;是否纳入集中4A管理=centralized_4a_status;业务IP=business_ip;管理IP=management_ip;存储IP=storage_ip;MDCN IP=mdnc_ip;网卡数量=nic_count;HBA卡数量=hba_count;登录端口=login_port;DMZ主机状态=dmz_host_status;外置存储类型=external_storage_type;外置存储IP=external_storage_ip;所属业务集群信息=business_cluster_info;业务系统级别=business_system_level;负责人联系方式=owner_contact;负责人邮箱=owner_email;外包负责人联系方式=outsourced_owner_contact;外包负责人邮箱=outsourced_owner_email;单点故障影响=single_point_failure_impact"), "keys": ("business_ip", "business_system_name", "device_type")},
    "os_host_account": {"table": "asset_os_host_accounts", "label": "主机账号清单", "domains": ("S-OS",), "workbook": "accounts", "sheet": "主机账号清单", "fields": _fields("主机名=host_name;主机IP=host_ip;用户名=username;账号类型=account_type;外包联系人=partner_contact;外包联系人电话=partner_contact_phone;OS维保组=os_maintenance_group;移动负责人=mobile_owner;移动负责人电话=mobile_owner_phone;用途说明=purpose"), "keys": ("host_ip", "username")},
}

WORKBOOK_TABLES = {
    "assets": ("system_profile", "system_operations", "asset_overview", "physical_host", "cloud_host", "database_server", "filesystem_plan", "user_plan", "middleware", "network_mapping", "database_source", "certificate"),
    "interfaces": ("interface",),
    "devices": ("os_device", "filesystem_plan", "user_plan", "network_mapping"),
    "accounts": ("os_host_account",),
    "k8s": ("k8s_service",),
}

def normalize_header(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).replace("\r", "").replace("\n", " ")
    return re.sub(r"\s+", "", text).rstrip("*").casefold()

TABLES["system_operations"]["fields"] = _fields("层级=operation_level;转维情况=handover_status;主管&部门-科室=department_owner;厂商名-负责人&电话&邮箱=vendor_contact;运维一、二线负责人=operations_owner;备注=remarks")
TABLES["os_device"]["fields"] = _fields("资源池=resource_pool;所属POD=pod_name;所属应用模块=application_module;宕机影响其他应用模块=outage_impact_modules;业务部门=business_department;业务系统名称（需与运管备案业务系统名称一致）=business_system_name;设备类型（物理机/虚拟机）=device_type;操作系统类型及版本=os_type_version;OS维保厂商=os_maintenance_vendor;OS维保厂商(联系人/电话)=os_vendor_contact;OS维保结束时间=os_maintenance_end_at;是否接入集中化4A=centralized_4a_status;业务IP=business_ip;管理IP（如有）=management_ip;存储网IP=storage_ip;MDNC IP=mdnc_ip;网卡（块）=nic_count;HBA卡（块）=hba_count;登陆端口=login_port;是否属于DMZ域主机=dmz_host_status;外接存储类型（如有使用需填写）=external_storage_type;外接存储IP（如有使用需填写）=external_storage_ip;业务集群信息=business_cluster_info;业务系统考核等级=business_system_level;业务局方负责人/电话=owner_contact;业务局方负责人邮箱=owner_email;业务代维负责人/电话=outsourced_owner_contact;业务代维负责人邮箱=outsourced_owner_email;单点故障是否影响业务=single_point_failure_impact")
TABLES["os_host_account"]["fields"] = _fields("主机名=host_name;主机IP=host_ip;用户名=username;账号类型=account_type;责任合作方联系人=partner_contact;责任合作方联系方式=partner_contact_phone;OS维护组=os_maintenance_group;移动负责人=mobile_owner;移动负责人联系方式=mobile_owner_phone;用途=purpose")
TABLES["database_source"]["fields"] += (("处理时间", "handled_at_text"),)
HEADER_VARIANTS = {
    "physical_host": (
        TABLES["physical_host"]["fields"],
        _fields("主机名=host_name;物理机=physical_machine;主机类型=host_type;交维情况=handover_status;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内置盘（GB）=internal_disk_gb;VIP=vip;业务网IPV4=business_ipv4;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;网卡 （块）=nic_count;HBA卡 （块）=hba_count;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;机柜位置=cabinet_location;序列号=serial_number;注意事项=notes;目前存在的问题=current_issues"),
        _fields("主机名=host_name;物理机=physical_machine;主机类型=host_type;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内置盘（GB）=internal_disk_gb;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;网卡 （块）=nic_count;HBA卡 （块）=hba_count;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;机柜位置=cabinet_location;序列号=serial_number;注意事项=notes;目前存在的问题=current_issues"),
        _fields("主机名=host_name;物理机=physical_machine;主机类型=host_type;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内置盘（GB）=internal_disk_gb;VIP=vip;业务网IPV4=business_ipv4;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;网卡 （块）=nic_count;HBA卡 （块）=hba_count;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;机柜位置=cabinet_location;序列号=serial_number;注意事项=notes;目前存在的问题=current_issues"),
    ),
    "cloud_host": (
        TABLES["cloud_host"]["fields"],
        _fields("名称=host_name;主机类型=host_type;交维情况=handover_status;规格=specification;块存储=block_storage;VIP=vip;业务网IPV4=business_ipv4;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes"),
        _fields("名称=host_name;主机类型=host_type;规格=specification;块存储=block_storage;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes"),
        _fields("名称=host_name;主机类型=host_type;规格=specification;块存储=block_storage;VIP=vip;业务网IPV4=business_ipv4;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes"),
    ),
    "middleware": (
        TABLES["middleware"]["fields"],
        _fields("中间件名称=middleware_name;版本=version_text;功能点=function_point;端口=listen_port;JDK版本=jdk_version;启动命令=start_command;停止命令=stop_command;日志路径=log_path;服务器=server_name"),
    ),
    "database_source": (
        _fields("模块名=module_name;服务器=server_name;数据库用户=database_user;处理人=handler;数据源配置文件位置=data_source_config_path"),
        _fields("模块名=module_name;服务器=server_name;数据库用户=database_user;处理时间=handled_at_text;数据源配置文件位置=data_source_config_path"),
    ),
}

UPDATED_TEMPLATE_HEADERS = {
    "system_profile": _fields("系统名称=system_name;所属域=business_domain;系统等级=system_level;使用状态=usage_status;环境=environment;系统架构=architecture;系统概述=system_overview;是否一级云=tier1_cloud_status;是否二级云（包括x86、三水等）=tier2_cloud_status;工程频率/月=engineering_frequency_per_month;使用人=system_users;保障渠道=support_channel;数据库版本=database_version;前台访问地址/域名=frontend_url;控制台地址=console_url;备注=remarks"),
    "physical_host": _fields("主机名=host_name;物理机=physical_machine;主机类型=host_type;操作系统内核版本=os_kernel_version;交维情况=handover_status;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内存品牌/频率=memory_brand_frequency;内置盘（GB）=internal_disk_gb;硬盘类型/品牌=disk_type_brand;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;网卡 （块）=nic_count;HBA卡 （块）=hba_count;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;机柜位置=cabinet_location;序列号=serial_number;注意事项=notes;目前存在的问题=current_issues"),
    "cloud_host": _fields("名称=host_name;主机类型=host_type;操作系统内核版本=os_kernel_version;交维情况=handover_status;CPU (颗)=cpu_cores;内存 (GB)=memory_gb;内存品牌/频率=memory_brand_frequency;内置盘（GB）=internal_disk_gb;硬盘类型/品牌=disk_type_brand;VIP=vip;业务网IPV4=business_ipv4;映射IP=mapped_ip;承载网IP=bearer_network_ip;存储网IP=storage_network_ip;登录端口=login_port;部署应用/模块=deployed_application;部署位置 源码位置：/u01/=deployment_path;机房位置=room_location;注意事项=notes"),
    "filesystem_plan": _fields("主机名/主机组=host_or_group;IP地址=ip_address;挂载点&目录=mount_path;是否镜像=is_mirrored;是否共享=is_shared;外置存储=external_storage;容量(GB)=capacity_gb;用途说明=purpose;所属vg=volume_group;lv名称=logical_volume_name;备注=remarks"),
    "user_plan": _fields("主机名/主机组=host_or_group;IP地址=ip_address;帐号名=account_name;用户ID=user_id_text;主组名=primary_group;组ID=group_id_text;关联组=associated_groups;路径目录=home_path;用途=purpose"),
}

for table_code, updated_headers in UPDATED_TEMPLATE_HEADERS.items():
    existing_fields = TABLES[table_code]["fields"]
    existing_codes = {column for _, column in existing_fields}
    HEADER_VARIANTS[table_code] = (*HEADER_VARIANTS.get(table_code, (existing_fields,)), updated_headers)
    TABLES[table_code]["fields"] = existing_fields + tuple(
        (header, column) for header, column in updated_headers if column not in existing_codes
    )

NUMERIC_FIELDS = {"cpu_cores", "memory_gb", "internal_disk_gb", "nic_count", "hba_count", "capacity_gb", "memory_limit_g", "memory_request_g", "cpu_limit_m", "cpu_request_m", "replica_count", "remaining_days"}
DATE_FIELDS = {"online_at", "os_maintenance_end_at", "handled_at_text", "issue_date", "expiry_date"}

NEW_OS_TABLES = ("system_profile", "system_operations", "asset_overview", "physical_host", "cloud_host", "filesystem_plan", "user_plan", "database_source")
HOST_ADDITIONS = _fields("资源池=resource_pool;所属POD=pod_name;管理IP=management_ip;是否属于DMZ域=dmz_host_status;是否接入数智化部4A=centralized_4a_status;外接存储类型=external_storage_type;外接存储IP=external_storage_ip;业务集群信息=business_cluster_info;宕机影响的其他应用模块=outage_impact_modules;单点故障是否影响业务=single_point_failure_impact")
NEW_FIELDS = {
    "physical_host": HOST_ADDITIONS + _fields("操作系统类型及版本=os_type_version;硬件维保厂商=hardware_vendor;硬件维保联系人及电话=hardware_vendor_contact;硬件维保结束日期=hardware_maintenance_end"),
    "cloud_host": HOST_ADDITIONS,
    "network_mapping": (("VIP", "vip"),),
    "os_host_account": _fields("序号=sequence_no;路径目录=home_path;环境变量=environment_variables;备注=remarks"),
}
CURRENT_HEADERS = {code: item["fields"] for code, item in TABLES.items()}
CURRENT_HEADERS.update(UPDATED_TEMPLATE_HEADERS)
CURRENT_HEADERS.update({
    "physical_host": tuple(("物理机型号" if code == "physical_machine" else label, code)
                           for label, code in UPDATED_TEMPLATE_HEADERS["physical_host"]) + NEW_FIELDS["physical_host"],
    "cloud_host": UPDATED_TEMPLATE_HEADERS["cloud_host"] + HOST_ADDITIONS,
    "network_mapping": TABLES["network_mapping"]["fields"] + NEW_FIELDS["network_mapping"],
    "os_host_account": _fields("序号=sequence_no;IP=host_ip;用户名=username;路径目录=home_path;环境变量=environment_variables;用途=purpose;备注=remarks"),
    "database_source": tuple(pair for pair in TABLES["database_source"]["fields"] if pair[1] != "handled_at_text"),
})
for code, fields in NEW_FIELDS.items():
    prior = TABLES[code]["fields"]
    HEADER_VARIANTS.setdefault(code, (prior,))
    TABLES[code]["fields"] = prior + fields
for code in NEW_OS_TABLES:
    if "S-OS" not in TABLES[code]["domains"]:
        TABLES[code]["domains"] += ("S-OS",)


def field_sql_type(code: str) -> str:
    return "TEXT"

COMMON_COLUMNS = (
    ("id", "BIGSERIAL"), ("system_id", "BIGINT NOT NULL"), ("review_domain", "VARCHAR(8) NOT NULL"),
    ("record_key", "VARCHAR(128) NOT NULL"), ("record_key_quality", "VARCHAR(16) NOT NULL"),
    ("record_status", "VARCHAR(16) NOT NULL DEFAULT 'active'"), ("version", "INTEGER NOT NULL DEFAULT 1"),
    ("source_extraction_id", "BIGINT"), ("source_run_id", "BIGINT"), ("source_file", "TEXT"),
    ("source_sheet", "TEXT"), ("source_row_number", "INTEGER"), ("source_row_hash", "CHAR(64)"),
    ("created_at", "TIMESTAMPTZ NOT NULL DEFAULT now()"), ("updated_at", "TIMESTAMPTZ NOT NULL DEFAULT now()"),
    ("invalidated_at", "TIMESTAMPTZ"),
)

def history_fields(table_code: str) -> dict[str, str]:
    item = TABLES[table_code]
    return {**{column: header for header, column in item["fields"]}, "record_status": "记录状态"}

def expected_headers(table_code: str) -> tuple[str, ...]:
    return tuple(normalize_header(header) for header, _ in TABLES[table_code]["fields"])

def db_columns(table_code: str) -> tuple[tuple[str, str], ...]:
    fields = TABLES[table_code]["fields"]
    business = tuple((column, "TEXT NOT NULL DEFAULT ''" if column == "system_name" else "TEXT") for _, column in fields)
    derived = tuple((column + "_number", "NUMERIC") for _, column in fields if column in NUMERIC_FIELDS)
    derived += tuple((column + "_parsed", "TIMESTAMPTZ") for _, column in fields if column in DATE_FIELDS)
    return COMMON_COLUMNS + business + derived

def allowed_tables(domain: str) -> dict:
    return {code: item for code, item in TABLES.items() if domain in item["domains"]}
