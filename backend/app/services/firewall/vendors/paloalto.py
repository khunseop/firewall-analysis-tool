# backend/app/services/firewall/vendors/paloalto.py
import time
import datetime
import logging
import requests
import xml.etree.ElementTree as ET
import paramiko
import re

import pandas as pd

from ..interface import FirewallInterface
from ..exceptions import FirewallAuthenticationError, FirewallConnectionError, FirewallAPIError

# SSL 설정 (urllib3 버전 호환성 고려)
# Palo Alto 장비와의 통신을 위해 레거시 암호화 스위트(DES-CBC3-SHA)를 허용하도록 설정합니다.
try:
    requests.packages.urllib3.util.ssl_.DEFAULT_CIPHERS += ':DES-CBC3-SHA'
except AttributeError:
    pass
# 자체 서명된 인증서를 사용하는 경우가 많으므로 SSL 경고를 비활성화합니다.
requests.packages.urllib3.disable_warnings()


class PaloAltoAPI(FirewallInterface):
    """
    Palo Alto 차세대 방화벽(PAN-OS)을 위한 연동 클래스입니다.
    XML API와 SSH(Paramiko)를 모두 사용하여 데이터를 추출합니다.
    """
    def __init__(self, hostname: str, username: str, password: str) -> None:
        super().__init__(hostname, username, password)
        self.base_url = f'https://{hostname}/api/'
        self.api_key = None

    def connect(self) -> bool:
        """
        방화벽에 연결하고 API 키를 발급받습니다.
        """
        try:
            self.api_key = self._get_api_key(self.username, self._password)
            self._connected = True
            return True
        except Exception as e:
            self.logger.error(f"Palo Alto 연결 실패: {e}")
            self._connected = False
            return False

    def disconnect(self) -> bool:
        """
        연결을 종료합니다. Palo Alto API는 상태 유지가 아니므로 키를 무효화합니다.
        """
        self.api_key = None
        self._connected = False
        return True

    def test_connection(self) -> bool:
        """연결 상태를 테스트합니다."""
        return self.connect()

    @staticmethod
    def _get_member_texts(xml_elements) -> list:
        """XML 요소 리스트에서 텍스트 값만 추출하여 리스트로 반환합니다."""
        try:
            return [element.text for element in xml_elements if element.text is not None]
        except Exception:
            return []

    @staticmethod
    def list_to_string(list_data: list) -> str:
        """리스트 요소를 콤마(,)로 구분된 문자열로 변환합니다. 콤마를 포함한 항목은 따옴표로 감쌉니다."""
        processed = []
        for item in list_data:
            s = str(item)
            processed.append(f'"{s}"' if ',' in s else s)
        return ','.join(processed)

    def get_api_data(self, parameters, timeout: int = 10000):
        """
        Palo Alto XML API에 HTTP GET 요청을 보냅니다.
        
        Args:
            parameters: API 요청 파라미터 (dict 또는 tuple)
            timeout: 요청 타임아웃 (초)
        """
        try:
            response = requests.get(
                self.base_url,
                params=parameters,
                verify=False,  # SSL 인증서 검증 비활성화
                timeout=timeout
            )
            if response.status_code != 200:
                raise FirewallAPIError(f"API 요청 실패 (상태 코드: {response.status_code}): {response.text}")
            return response
        except requests.exceptions.Timeout:
            raise FirewallConnectionError("API 요청 시간 초과")
        except requests.exceptions.ConnectionError:
            raise FirewallConnectionError(f"API 서버 연결 실패: {self.hostname}")
        except requests.exceptions.RequestException as e:
            raise FirewallAPIError(f"API 요청 중 오류 발생: {str(e)}")

    def _get_api_key(self, username: str, password: str) -> str:
        """
        XML API 사용을 위한 API 키를 생성합니다.
        
        Palo Alto는 'type=keygen' 요청을 통해 사용자 인증 후 세션 대신 사용할 키를 발급합니다.
        """
        try:
            keygen_params = (
                ('type', 'keygen'),
                ('user', username),
                ('password', password)
            )
            response = self.get_api_data(keygen_params)
            tree = ET.fromstring(response.text)
            # 결과 XML에서 /result/key 경로의 텍스트를 추출
            key_element = tree.find('./result/key')
            if key_element is None:
                raise FirewallAuthenticationError("API 키를 찾을 수 없습니다")
            return key_element.text
        except ET.ParseError:
            raise FirewallAPIError("API 응답 XML 파싱 실패")
        except Exception as e:
            raise FirewallAuthenticationError(f"API 키 생성 실패: {str(e)}")

    def get_config(self, config_type: str = 'running') -> str:
        """
        방화벽의 설정을 XML 형태로 가져옵니다.
        
        xpath='/config'를 사용하여 전체 설정 트리를 요청합니다.
        """
        action = 'show' if config_type == 'running' else 'get'
        params = (
            ('key', self.api_key),
            ('type', 'config'),
            ('action', action),
            ('xpath', '/config')
        )
        response = self.get_api_data(params)
        return response.text

    def get_system_info(self) -> pd.DataFrame:
        """장비의 시스템 정보를 조회합니다."""
        params = (
            ('type', 'op'),
            ('cmd', '<show><system><info/></system></show>'),
            ('key', self.api_key)
        )
        response = self.get_api_data(params)
        tree = ET.fromstring(response.text)
        uptime = tree.findtext("./result/system/uptime")
        info = {
            "hostname": tree.findtext("./result/system/hostname"),
            "ip_address": tree.findtext("./result/system/ip-address"),
            "mac_address": tree.findtext("./result/system/mac-address"),
            "uptime": uptime.split(" ")[0] if uptime else None,
            "model": tree.findtext("./result/system/model"),
            "serial_number": tree.findtext("./result/system/serial"),
            "sw_version": tree.findtext("./result/system/sw-version"),
            "app_version": tree.findtext("./result/system/app-version"),
        }
        return pd.DataFrame(info, index=[0])

    def export_security_rules(self, **kwargs) -> pd.DataFrame:
        """
        보안 정책(Security Rules)을 추출하여 DataFrame으로 변환합니다.
        
        Palo Alto XML 구조 분석:
        1. /config/devices/entry/vsys/entry 경로를 통해 각 가상 시스템(VSYS)에 접근합니다.
        2. 각 VSYS 내부의 rulebase/security/rules/entry 경로를 순회하며 개별 정책을 파싱합니다.
        3. <disabled> 태그 존재 여부에 따라 정책의 활성화 상태를 판단합니다.
        """
        config_type = kwargs.get('config_type', 'running')
        config_xml = self.get_config(config_type)
        tree = ET.fromstring(config_xml)
        
        # 모든 VSYS 항목 탐색
        vsys_entries = tree.findall('./result/config/devices/entry/vsys/entry')
        security_rules = []

        for vsys in vsys_entries:
            vsys_name = vsys.attrib.get('name')
            # 해당 VSYS의 보안 정책 기지(rulebase) 탐색
            rulebase = vsys.findall('./rulebase/security/rules/entry')
            for idx, rule in enumerate(rulebase):
                rule_name = str(rule.attrib.get('name'))
                
                # PAN-OS XML: <disabled>yes</disabled> 이면 비활성 상태입니다.
                disabled_list = self._get_member_texts(rule.findall('./disabled'))
                is_disabled = (self.list_to_string(disabled_list).strip().lower() == "yes")
                # 내부 표준에 따라 활성은 'Y', 비활성은 'N'으로 변환
                disabled_status = "Y" if not is_disabled else "N"
                
                # 각 정책 구성 요소(객체)들을 콤마 구분 문자열로 추출
                action = self.list_to_string(self._get_member_texts(rule.findall('./action')))
                source = self.list_to_string(self._get_member_texts(rule.findall('./source/member')))
                user = self.list_to_string(self._get_member_texts(rule.findall('./source-user/member')))
                destination = self.list_to_string(self._get_member_texts(rule.findall('./destination/member')))
                service = self.list_to_string(self._get_member_texts(rule.findall('./service/member')))
                application = self.list_to_string(self._get_member_texts(rule.findall('./application/member')))

                # 출발지/목적지 존, 로그 포워딩 프로파일 (Palo Alto 전용 필드)
                from_zone = self.list_to_string(self._get_member_texts(rule.findall('./from/member')))
                to_zone = self.list_to_string(self._get_member_texts(rule.findall('./to/member')))
                log_setting = self.list_to_string(self._get_member_texts(rule.findall('./log-setting')))

                # 보안 프로필 및 카테고리 정보 추출
                url_filtering = self.list_to_string(self._get_member_texts(rule.findall('./profile-setting/profiles/url-filtering/member')))
                category = self.list_to_string(self._get_member_texts(rule.findall('./category/member')))
                category = "any" if not category else category
                
                # 설명(Description) 필드 줄바꿈 제거
                description_list = self._get_member_texts(rule.findall('./description'))
                description = self.list_to_string([desc.replace('\n', ' ') for desc in description_list])

                rule_info = {
                    "vsys": vsys_name,
                    "seq": idx + 1,
                    "rule_name": rule_name,
                    "enable": disabled_status,
                    "action": action,
                    "source": source,
                    "user": user,
                    "destination": destination,
                    "service": service,
                    "application": application,
                    "security_profile": url_filtering,
                    "category": category,
                    "description": description,
                    "from_zone": from_zone,
                    "to_zone": to_zone,
                    "log_setting": log_setting,
                }
                security_rules.append(rule_info)

        return pd.DataFrame(security_rules)

    def export_nat_rules(self) -> list:
        """NAT 정책(VSYS별 rulebase/nat/rules)을 추출합니다."""
        return parse_nat_rules(self.get_config())

    def export_network_objects(self) -> pd.DataFrame:
        """네트워크 주소 객체를 추출합니다."""
        config_xml = self.get_config()
        tree = ET.fromstring(config_xml)
        address_entries = tree.findall('./result/config/devices/entry/vsys/entry/address/entry')
        address_objects = []

        for address in address_entries:
            address_name = address.attrib.get('name')
            # ip-netmask, ip-range, fqdn 중 하나를 가짐
            address_type = address.find('*').tag if address.find('*') is not None else ""
            member_elements = address.findall(f'./{address_type}')
            members = [elem.text for elem in member_elements if elem.text is not None]

            object_info = {
                "Name": address_name,
                "Type": address_type,
                "Value": self.list_to_string(members)
            }
            address_objects.append(object_info)

        return pd.DataFrame(address_objects)

    def export_network_group_objects(self) -> pd.DataFrame:
        """네트워크 주소 그룹 객체를 추출합니다."""
        config_xml = self.get_config()
        tree = ET.fromstring(config_xml)
        group_entries = tree.findall('./result/config/devices/entry/vsys/entry/address-group/entry')
        group_objects = []

        for group in group_entries:
            group_name = group.attrib.get('name')
            member_elements = group.findall('./static/member')
            members = [elem.text for elem in member_elements if elem.text is not None]

            group_info = {
                "Group Name": group_name,
                "Entry": self.list_to_string(members)
            }
            group_objects.append(group_info)

        return pd.DataFrame(group_objects)

    def export_service_objects(self) -> pd.DataFrame:
        """서비스(포트) 객체를 추출합니다."""
        config_xml = self.get_config()
        tree = ET.fromstring(config_xml)
        service_entries = tree.findall('./result/config/devices/entry/vsys/entry/service/entry')
        service_objects = []

        for service in service_entries:
            service_name = service.attrib.get('name')
            protocol_elem = service.find('protocol')
            if protocol_elem is not None:
                for protocol in protocol_elem:
                    protocol_name = protocol.tag
                    port = protocol.find('port').text if protocol.find('port') is not None else None

                    service_info = {
                        "Name": service_name,
                        "Protocol": protocol_name,
                        "Port": port,
                    }
                    service_objects.append(service_info)

        return pd.DataFrame(service_objects)

    def export_service_group_objects(self) -> pd.DataFrame:
        """서비스 그룹 객체를 추출합니다."""
        config_xml = self.get_config()
        tree = ET.fromstring(config_xml)
        group_entries = tree.findall('./result/config/devices/entry/vsys/entry/service-group/entry')
        group_objects = []

        for group in group_entries:
            group_name = group.attrib.get('name')
            member_elements = group.findall('./members/member')
            members = [elem.text for elem in member_elements if elem.text is not None]

            group_info = {
                "Group Name": group_name,
                "Entry": self.list_to_string(members),
            }
            group_objects.append(group_info)

        return pd.DataFrame(group_objects)

    def export_last_hit_date(self, vsys: list[str] | set[str] | None = None) -> pd.DataFrame:
        """
        XML API를 사용하여 정책별 히트 카운트 및 날짜 정보를 조회합니다.

        Palo Alto XML API 응답 구조:
        - member_texts[1]: Hit Count
        - member_texts[2]: Last Hit Timestamp (Epoch)
        - member_texts[4]: First Hit Timestamp (Epoch)
        """
        results: list[dict] = []

        def _ts_to_date(ts_int: int) -> str | None:
            if ts_int == 0:
                return None
            return datetime.datetime.fromtimestamp(ts_int).strftime('%Y-%m-%d')

        def _fetch_vsys_hit(vsys_name: str) -> list[dict]:
            params = (
                ('type', 'op'),
                (
                    'cmd',
                    f"<show><rule-hit-count><vsys><vsys-name><entry name='{vsys_name}'>"
                    "<rule-base><entry name='security'><rules><all/></rules></entry></rule-base>"
                    "</entry></vsys-name></vsys></rule-hit-count></show>"
                ),
                ('key', self.api_key)
            )
            response = self.get_api_data(params)
            tree = ET.fromstring(response.text)
            rule_entries = tree.findall('./result/rule-hit-count/vsys/entry/rule-base/entry/rules/entry')

            vsys_results: list[dict] = []
            for rule in rule_entries:
                rule_name = str(rule.attrib.get('name'))

                # 기본 정책 제외
                if rule_name in ('intrazone-default', 'interzone-default'):
                    continue

                member_texts = self._get_member_texts(rule)
                try:
                    hit_count = int(member_texts[1])
                    last_hit_ts = int(member_texts[2])
                    first_hit_ts = int(member_texts[4])
                except (IndexError, ValueError) as e:
                    self.logger.error("히트 카운트 파싱 오류 (%s): %s", rule_name, e)
                    continue

                unused_days = 99999 if first_hit_ts == 0 else (
                    datetime.datetime.now() - datetime.datetime.fromtimestamp(last_hit_ts)
                ).days

                vsys_results.append({
                    "vsys": vsys_name,
                    "rule_name": rule_name,
                    "hit_count": hit_count,
                    "first_hit_date": _ts_to_date(first_hit_ts),
                    "last_hit_date": _ts_to_date(last_hit_ts),
                    "unused_days": unused_days,
                })
            return vsys_results

        target_vsys_list: list[str] = [str(v) for v in vsys] if vsys else ['vsys1']

        for vsys_name in target_vsys_list:
            try:
                results.extend(_fetch_vsys_hit(vsys_name))
            except Exception as e:
                self.logger.warning("VSYS %s hit-date 조회 실패: %s", vsys_name, e)

        return pd.DataFrame(results)

    def export_last_hit_date_ssh(
        self,
        vsys: list[str] | set[str] | None = None,
        timeout: int = 3600,
        os_version: str | None = None,
        command_mode: str | None = None,
    ) -> pd.DataFrame:
        """
        SSH 인터랙티브 쉘을 사용하여 정책 히트 정보를 정밀하게 추출합니다.
        API 응답이 부정확하거나 누락된 데이터가 있을 때 대안으로 사용됩니다.

        주요 로직:
        1. Paramiko를 통한 SSH 세션 수립 및 인터랙티브 쉘(invoke_shell) 실행.
        2. 프롬프트('>', '#')가 나타날 때까지 버퍼를 읽는 `read_until_prompt` 구현.
        3. CLI 환경 설정을 조정: scripting-mode ON(파싱 최적화), pager OFF(중단 없는 출력).
        4. 정책 정보를 출력하는 CLI 명령 실행 및 수천 줄에 달하는 출력을 수집.
        5. 정규식(Regex)을 사용하여 정책 이름, vsys, 히트 수, 타임스탬프를 한 줄씩 파싱.
           - 타임스탬프 포맷(예: Tue Nov 4 00:50:48 2025)을 정규화하여 처리.

        명령 버전은 command_mode로 지정한다.
          - "vsys_all": `vsys all` 한 번에 조회 (PAN-OS 10+에서 vsys-name 명령이 멈추는 문제 대응)
          - "vsys_name": vsys별 `vsys vsys-name {vsys}` 조회
        command_mode가 None이면(사용자 지정이 없는 내부 호출) os_version으로 자동 판단한다.
        """
        if command_mode in ("vsys_all", "vsys_name"):
            use_vsys_all_cmd = command_mode == "vsys_all"
        else:
            major_version = None
            if os_version:
                match = re.match(r'^\s*(\d+)', os_version)
                major_version = int(match.group(1)) if match else None
            use_vsys_all_cmd = major_version is not None and major_version >= 10

        target_vsys_list: list[str] = ['vsys1']
        if vsys:
            target_vsys_list = [str(v) for v in vsys]

        self.logger.info(f"Palo Alto SSH 기반 히트 정보 수집 시작 (VSYS: {target_vsys_list}, os_version: {os_version})")
        all_results = []

        ssh = None
        try:
            # SSH 클라이언트 설정 및 접속
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(
                self.hostname, port=22,
                username=self.username, password=self._password,
                timeout=20, look_for_keys=False, allow_agent=False
            )
            # vsys all 조회는 장비 연산 시간이 길어 응답 없는 구간이 생기는데, 그 사이 중간 장비의
            # idle timeout으로 세션이 조용히 끊기는 걸 막기 위해 주기적으로 keepalive 패킷을 보낸다.
            ssh.get_transport().set_keepalive(15)

            # 인터랙티브 쉘 채널 획득
            channel = ssh.invoke_shell()

            def read_until_prompt(prompt_pattern: str = r'>\s*$', timeout: int = 10, salvage_on_disconnect: bool = False) -> str:
                """쉘 프롬프트가 나타날 때까지 데이터를 계속해서 읽어들입니다.

                PAN-OS의 idle-timeout은 마지막 키 입력 이후 경과 시간 기준으로 동작하는 경우가
                있어서, 대용량 show 명령의 출력을 다 보낸 직후(또는 도중) 세션을 끊어버리고
                프롬프트를 아예 안 보내는 경우가 있다 — 이 경우 실제 데이터는 이미 output에 전부
                들어있는데 프롬프트 문자만 못 받아서 지금까지는 통째로 실패 처리했다.
                salvage_on_disconnect=True면, 끊김을 감지했을 때 데이터 구간 시작을 알리는
                구분선('----------')이 이미 수신됐다면 그 출력을 그대로 반환한다(연결 끊김
                자체는 로그로만 남김) — 데이터가 하나도 없는 상태에서 끊겼을 때는 여전히
                예외를 던진다."""
                output = ""
                start_time = time.time()
                while True:
                    if channel.recv_ready():
                        # 수신된 바이트를 UTF-8로 디코딩, 오류 무시
                        output += channel.recv(65535).decode('utf-8', errors='ignore')
                        # 프롬프트 기호(>, #)로 끝나면 수신 완료로 판단
                        if output.strip().endswith(('>', '#')):
                            return output
                    elif channel.closed or channel.eof_received or not ssh.get_transport().is_active():
                        if salvage_on_disconnect and '----------' in output:
                            self.logger.warning(
                                "SSH 세션이 끊겼지만 데이터 구간은 이미 수신됨 — 받은 출력으로 계속 진행합니다."
                            )
                            return output
                        # 연결이 끊겼는데 모르고 timeout까지 계속 기다리는 걸 방지 — 끊김을 감지하면 즉시 실패
                        raise ConnectionError(f"SSH 세션이 응답 대기 중 끊어졌습니다. 현재까지 수신된 출력:\n{output}")

                    if time.time() - start_time > timeout:
                        raise TimeoutError(f"쉘 프롬프트 대기 시간 초과. 현재 출력:\n{output}")

                    time.sleep(0.5)

            # 로그인 배너 및 초기 프롬프트 대기
            read_until_prompt(timeout=20)

            # CLI 자동화 설정: 스크립팅 모드 활성화 및 페이징 비활성화
            channel.send("set cli scripting-mode on\n")
            read_until_prompt()
            channel.send("set cli pager off\n")
            read_until_prompt()
            # 대용량 show 중 CLI idle timeout으로 세션이 끊기지 않도록 해제(never = 무제한).
            # 장비/버전이 명령을 지원하지 않아도 에러 후 프롬프트는 돌아오므로 수집은 계속 진행한다.
            channel.send("set cli timeout idle never\n")
            idle_out = read_until_prompt()
            self.logger.info(f"set cli timeout idle never 응답: {idle_out.strip()[-200:]}")

            def parse_timestamp(timestamp_str: str, rule_name: str) -> str | None:
                if timestamp_str == '-':
                    return None
                try:
                    # 날짜 사이의 중복 공백(한 자리 일자 대비)을 단일 공백으로 치환
                    normalized_ts = re.sub(r'\s+', ' ', timestamp_str)
                    # "%a %b %d %H:%M:%S %Y" 형식으로 파싱
                    dt_obj = datetime.datetime.strptime(normalized_ts, '%a %b %d %H:%M:%S %Y')
                    return dt_obj.strftime('%Y-%m-%d %H:%M:%S')
                except ValueError:
                    self.logger.warning(f"규칙 '{rule_name}'의 타임스탬프 파싱 실패: '{timestamp_str}'")
                    return None

            def compute_unused_days(last_hit_date_str: str | None) -> int:
                """API 버전(export_last_hit_date)과 동일한 규칙: 마지막 히트 이후 경과일.
                히트 이력이 없으면(한 번도 안 쓰임) 99999로 표시."""
                if not last_hit_date_str:
                    return 99999
                last_hit_dt = datetime.datetime.strptime(last_hit_date_str, '%Y-%m-%d %H:%M:%S')
                return (datetime.datetime.now() - last_hit_dt).days

            ts_or_dash = r'(?:[A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}\s+\d{4}|-)'

            # 확장 포맷: Rule Name, Vsys, Hit Count, Last Hit, Last Reset(무시),
            # First Hit, Rule Create [, Rule Modify, Rule UUID(끝까지 앵커링 안 하므로 무시)]
            extended_row_pattern_all_vsys = re.compile(
                rf'^(\S+)\s+(\S+)\s+(\d+)\s+({ts_or_dash})\s+({ts_or_dash})\s+({ts_or_dash})\s+({ts_or_dash})'
            )
            # 레거시(구버전) 포맷: Rule Name, Vsys, Hit Count, Last Hit Timestamp만 존재
            legacy_row_pattern_all_vsys = re.compile(
                rf'^(\S+)\s+(\S+)\s+(\d+)\s+({ts_or_dash})'
            )
            extended_row_pattern_per_vsys = re.compile(
                rf'^([a-zA-Z0-9/._-]+)\s+(\d+)\s+({ts_or_dash})\s+({ts_or_dash})\s+({ts_or_dash})\s+({ts_or_dash})'
            )
            legacy_row_pattern_per_vsys = re.compile(
                rf'^([a-zA-Z0-9/._-]+)\s+(\d+)\s+({ts_or_dash})'
            )

            if use_vsys_all_cmd:
                # PAN-OS 10+: vsys-name 단위 명령에서 장비가 응답 없이 멈추는 이슈의 워크어라운드.
                # "vsys all"로 전체 vsys를 한 번에 조회.
                # 컬럼: Rule Name, Vsys, Hit Count, Last Hit Timestamp, Last Reset Timestamp,
                #       First Hit Timestamp, Rule Create Timestamp, Rule Modify Timestamp, Rule UUID
                command = "show rule-hit-count vsys all rule-base security rules all\n"
                self.logger.info(f"명령 실행: {command.strip()}")
                channel.send(command)

                # 대량의 정책 정보 출력을 고려하여 긴 타임아웃 적용 (호출자가 지정, 기본 3600초)
                # salvage_on_disconnect: 데이터를 다 받은 직후 장비가 idle-timeout 등으로
                # 세션을 끊어버려도(프롬프트 없이) 이미 받은 데이터는 버리지 않는다.
                output = read_until_prompt(timeout=timeout, salvage_on_disconnect=True)
                self.logger.info("데이터 수신 완료, 파싱 시작.")

                lines = output.splitlines()
                parsing_started = False
                for line in lines:
                    line = line.strip()
                    if not line:
                        continue

                    # CLI 출력에서 데이터 섹션을 알리는 구분선(----------) 확인
                    if '----------' in line:
                        parsing_started = True
                        continue

                    if not parsing_started:
                        continue

                    # 기본 정책이 나타나면 사용자 정의 정책 영역 종료로 간주
                    if 'intrazone-default' in line or 'interzone-default' in line:
                        continue

                    match = extended_row_pattern_all_vsys.match(line)
                    if match:
                        rule_name, vsys_name, hit_count_str, last_hit_ts, _last_reset_ts, first_hit_ts, rule_create_ts = match.groups()
                    else:
                        match = legacy_row_pattern_all_vsys.match(line)
                        if not match:
                            continue
                        rule_name, vsys_name, hit_count_str, last_hit_ts = match.groups()
                        first_hit_ts, rule_create_ts = None, None

                    if target_vsys_list and vsys_name not in target_vsys_list:
                        continue

                    last_hit_date = parse_timestamp(last_hit_ts, rule_name)
                    all_results.append({
                        "vsys": vsys_name,
                        "rule_name": rule_name,
                        "hit_count": int(hit_count_str),
                        "first_hit_date": parse_timestamp(first_hit_ts, rule_name) if first_hit_ts is not None else None,
                        "last_hit_date": last_hit_date,
                        "rule_create_date": parse_timestamp(rule_create_ts, rule_name) if rule_create_ts is not None else None,
                        "unused_days": compute_unused_days(last_hit_date),
                    })
            else:
                for vsys_name in target_vsys_list:
                    command = f"show rule-hit-count vsys vsys-name {vsys_name} rule-base security rules all\n"
                    self.logger.info(f"VSYS {vsys_name} 명령 실행: {command.strip()}")
                    channel.send(command)

                    # 대량의 정책 정보 출력을 고려하여 긴 타임아웃 적용 (호출자가 지정, 기본 3600초)
                    # salvage_on_disconnect: 이 VSYS 데이터를 다 받은 직후 세션이 끊겨도 버리지 않는다.
                    # (다음 VSYS 반복에서 끊긴 채널에 send()하면 예외가 나서 자연스럽게 상위로 전파된다.)
                    output = read_until_prompt(timeout=timeout, salvage_on_disconnect=True)
                    self.logger.info(f"VSYS {vsys_name} 데이터 수신 완료, 파싱 시작.")

                    lines = output.splitlines()
                    parsing_started = False
                    for line in lines:
                        line = line.strip()
                        if not line:
                            continue

                        # CLI 출력에서 데이터 섹션을 알리는 구분선(----------) 확인
                        if '----------' in line:
                            parsing_started = True
                            continue

                        if not parsing_started:
                            continue

                        # 기본 정책이 나타나면 사용자 정의 정책 영역 종료로 간주
                        if 'intrazone-default' in line or 'interzone-default' in line:
                            break

                        match = extended_row_pattern_per_vsys.match(line)
                        if match:
                            rule_name, hit_count_str, last_hit_ts, _last_reset_ts, first_hit_ts, rule_create_ts = match.groups()
                        else:
                            match = legacy_row_pattern_per_vsys.match(line)
                            if not match:
                                continue
                            rule_name, hit_count_str, last_hit_ts = match.groups()
                            first_hit_ts, rule_create_ts = None, None

                        last_hit_date = parse_timestamp(last_hit_ts.strip(), rule_name)
                        all_results.append({
                            "vsys": vsys_name,
                            "rule_name": rule_name,
                            "hit_count": int(hit_count_str),
                            "first_hit_date": parse_timestamp(first_hit_ts, rule_name) if first_hit_ts is not None else None,
                            "last_hit_date": last_hit_date,
                            "rule_create_date": parse_timestamp(rule_create_ts, rule_name) if rule_create_ts is not None else None,
                            "unused_days": compute_unused_days(last_hit_date),
                        })

        except paramiko.AuthenticationException:
            self.logger.error(f"SSH 인증 실패: {self.hostname}")
            raise FirewallAuthenticationError(f"SSH 인증 실패: {self.hostname}")
        except paramiko.SSHException as e:
            self.logger.error(f"SSH 연결 오류: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 연결 오류: {self.hostname}")
        except TimeoutError as e:
            self.logger.error(f"SSH 명령 타임아웃: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 명령 타임아웃: {self.hostname}")
        except Exception as e:
            self.logger.error(f"SSH 수집 중 예기치 않은 오류 발생: {self.hostname}, {e}", exc_info=True)
            raise FirewallAPIError(f"SSH 수집 중 오류: {str(e)}")
        finally:
            if ssh:
                ssh.close()
                self.logger.info(f"SSH 연결 종료: {self.hostname}")

        return pd.DataFrame(all_results)

    def export_resource_limits(self) -> dict:
        """
        SSH를 통해 장비의 리소스 한도(최대 정책/주소/서비스 개수 등)를 조회합니다.

        `show system state filter cfg.general.max*` 명령의 출력을 파싱하여
        Device의 threshold 필드명으로 매핑된 dict를 반환합니다.
        """
        self.logger.info(f"Palo Alto 리소스 한도 조회 시작: {self.hostname}")

        ssh = None
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(
                self.hostname, port=22,
                username=self.username, password=self._password,
                timeout=20, look_for_keys=False, allow_agent=False
            )

            # exec_command는 매 호출마다 새 세션이라 pager 설정이 적용되지 않아
            # 출력이 길면 --More-- 에서 멈춰 타임아웃남. 인터랙티브 쉘로 pager를 먼저 끈다
            # (export_last_hit_date_ssh와 동일한 패턴).
            channel = ssh.invoke_shell()

            def read_until_prompt(timeout: int = 10) -> str:
                output = ""
                start_time = time.time()
                while True:
                    if channel.recv_ready():
                        output += channel.recv(65535).decode('utf-8', errors='ignore')
                        if output.strip().endswith(('>', '#')):
                            return output
                    if time.time() - start_time > timeout:
                        raise TimeoutError(f"쉘 프롬프트 대기 시간 초과. 현재 출력:\n{output}")
                    time.sleep(0.5)

            read_until_prompt(timeout=20)  # 로그인 배너 및 초기 프롬프트 대기

            channel.send("set cli pager off\n")
            read_until_prompt()

            channel.send("show system state filter cfg.general.max*\n")
            output = read_until_prompt(timeout=30)

            return parse_resource_limits(output)

        except paramiko.AuthenticationException:
            self.logger.error(f"SSH 인증 실패: {self.hostname}")
            raise FirewallAuthenticationError(f"SSH 인증 실패: {self.hostname}")
        except paramiko.SSHException as e:
            self.logger.error(f"SSH 연결 오류: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 연결 오류: {self.hostname}")
        except TimeoutError as e:
            self.logger.error(f"SSH 명령 타임아웃: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 명령 타임아웃: {self.hostname}")
        except Exception as e:
            self.logger.error(f"리소스 한도 조회 중 예기치 않은 오류 발생: {self.hostname}, {e}", exc_info=True)
            raise FirewallAPIError(f"리소스 한도 조회 중 오류: {str(e)}")
        finally:
            if ssh:
                ssh.close()
                self.logger.info(f"SSH 연결 종료: {self.hostname}")

    # PAN-OS `show system info` 키 → Device 필드명 매핑
    _SYSTEM_INFO_KEY_MAP = {
        "hostname": "hostname",
        "uptime": "uptime",
        "model": "model",
        "serial": "serial_number",
        "sw-version": "os_version",
        "multi-vsys": "multi_vsys",
    }

    def export_system_info(self) -> dict:
        """
        SSH를 통해 장비의 기본 정보(hostname/uptime/model/serial/sw-version/multi-vsys)를 조회합니다.

        `show system info` 명령의 `key: value` 형식 출력을 파싱하여
        Device 필드명으로 매핑된 dict를 반환합니다.
        """
        self.logger.info(f"Palo Alto 시스템 정보 조회 시작: {self.hostname}")

        ssh = None
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh.connect(
                self.hostname, port=22,
                username=self.username, password=self._password,
                timeout=20, look_for_keys=False, allow_agent=False
            )

            channel = ssh.invoke_shell()

            def read_until_prompt(timeout: int = 10) -> str:
                output = ""
                start_time = time.time()
                while True:
                    if channel.recv_ready():
                        output += channel.recv(65535).decode('utf-8', errors='ignore')
                        if output.strip().endswith(('>', '#')):
                            return output
                    if time.time() - start_time > timeout:
                        raise TimeoutError(f"쉘 프롬프트 대기 시간 초과. 현재 출력:\n{output}")
                    time.sleep(0.5)

            read_until_prompt(timeout=20)  # 로그인 배너 및 초기 프롬프트 대기

            channel.send("set cli pager off\n")
            read_until_prompt()

            channel.send("show system info\n")
            output = read_until_prompt(timeout=30)

            info = {}
            for line in output.splitlines():
                match = re.match(r'^([\w-]+):\s*(.*)$', line.strip())
                if not match:
                    continue
                pan_key, value = match.group(1), match.group(2).strip()
                field = self._SYSTEM_INFO_KEY_MAP.get(pan_key)
                if field:
                    info[field] = value

            return info

        except paramiko.AuthenticationException:
            self.logger.error(f"SSH 인증 실패: {self.hostname}")
            raise FirewallAuthenticationError(f"SSH 인증 실패: {self.hostname}")
        except paramiko.SSHException as e:
            self.logger.error(f"SSH 연결 오류: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 연결 오류: {self.hostname}")
        except TimeoutError as e:
            self.logger.error(f"SSH 명령 타임아웃: {self.hostname}, {e}")
            raise FirewallConnectionError(f"SSH 명령 타임아웃: {self.hostname}")
        except Exception as e:
            self.logger.error(f"시스템 정보 조회 중 예기치 않은 오류 발생: {self.hostname}, {e}", exc_info=True)
            raise FirewallAPIError(f"시스템 정보 조회 중 오류: {str(e)}")
        finally:
            if ssh:
                ssh.close()
                self.logger.info(f"SSH 연결 종료: {self.hostname}")


# PAN-OS 리소스 한도 키 → Device threshold 필드명 매핑
_RESOURCE_LIMIT_KEY_MAP = {
    "max-policy-rule": "policy_threshold",
    "max-address": "network_object_threshold",
    "max-address-group": "network_group_threshold",
    "max-service": "service_threshold",
    "max-service-group": "service_group_threshold",
}

# 값은 10진수(4000) 또는 16진수(0x9c40)로 섞여 나온다. 16진수를 먼저 시도해야 '0x…'의 '0'만 읽지 않는다.
_RESOURCE_LIMIT_LINE = re.compile(r'^cfg\.general\.(max-[\w-]+):\s*(0[xX][0-9a-fA-F]+|\d+)\s*$')


def parse_resource_limits(output: str) -> dict:
    """`show system state filter cfg.general.max*` 출력 → Device threshold 필드명: 값."""
    limits = {}
    for line in output.splitlines():
        match = _RESOURCE_LIMIT_LINE.match(line.strip())
        if not match:
            continue
        field = _RESOURCE_LIMIT_KEY_MAP.get(match.group(1))
        if field:
            limits[field] = int(match.group(2), 0) if match.group(2)[:2].lower() == "0x" else int(match.group(2))
    return limits


def _members(el, path: str) -> list:
    return [(m.text or "").strip() for m in el.findall(path) if (m.text or "").strip()]


def _text(el, path: str):
    found = el.find(path)
    value = (found.text or "").strip() if found is not None else ""
    return value or None


def _src_translation(rule) -> tuple:
    """(방식, 변환 주소 또는 인터페이스, 양방향)."""
    st = rule.find("./source-translation")
    if st is None or len(st) == 0:
        return None, None, False
    kind = st[0]
    if kind.tag == "static-ip":
        return "static-ip", _text(kind, "./translated-address"), _text(kind, "./bi-directional") == "yes"
    iface = kind.find("./interface-address")
    if iface is not None:
        name, ip = _text(iface, "./interface"), _text(iface, "./ip")
        return kind.tag, f"{name} ({ip})" if ip else name, False
    addrs = _members(kind, "./translated-address/member")
    return kind.tag, ",".join(addrs) or None, False


def parse_nat_rules(config_xml: str) -> list:
    """PAN-OS 설정 XML(/config)에서 VSYS별 NAT 규칙을 읽는다. 순서(seq)는 VSYS 안에서 1부터."""
    tree = ET.fromstring(config_xml)
    out = []
    for vsys in tree.findall("./result/config/devices/entry/vsys/entry"):
        vsys_name = vsys.attrib.get("name")
        for idx, rule in enumerate(vsys.findall("./rulebase/nat/rules/entry")):
            src_type, src_translated, bidir = _src_translation(rule)
            dt = rule.find("./destination-translation")
            if dt is None:
                dt = rule.find("./dynamic-destination-translation")
            desc = _text(rule, "./description")
            out.append({
                "vsys": vsys_name,
                "seq": idx + 1,
                "rule_name": str(rule.attrib.get("name")),
                "enable": _text(rule, "./disabled") != "yes",
                "nat_type": _text(rule, "./nat-type"),
                "from_zone": ",".join(_members(rule, "./from/member")),
                "to_zone": ",".join(_members(rule, "./to/member")),
                "to_interface": _text(rule, "./to-interface"),
                "source": ",".join(_members(rule, "./source/member")),
                "destination": ",".join(_members(rule, "./destination/member")),
                "service": _text(rule, "./service"),
                "src_translation_type": src_type,
                "src_translated": src_translated,
                "bidirectional": bidir,
                "dst_translated_address": _text(dt, "./translated-address") if dt is not None else None,
                "dst_translated_port": _text(dt, "./translated-port") if dt is not None else None,
                "description": desc.replace("\n", " ") if desc else None,
            })
    return out
