
import logging
from typing import List, Dict, Any, Set
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Policy, AnalysisTask,
    NetworkObject, NetworkGroup,
    Service, ServiceGroup
)

logger = logging.getLogger(__name__)


class UnreferencedObjectsAnalyzer:
    """
    어떠한 보안 정책에서도 참조되지 않는 고립된(Unreferenced) 객체를 탐지하는 분석 클래스입니다.
    
    네트워크 객체, 네트워크 그룹, 서비스 객체, 서비스 그룹 중 정책의 출발지(Source), 
    목적지(Destination), 서비스(Service) 항목에서 한 번도 호출되지 않은 객체들을 식별하여 
    방화벽 설정 최적화를 돕습니다.
    """

    def __init__(self, db_session: AsyncSession, task: AnalysisTask):
        """
        UnreferencedObjectsAnalyzer 초기화

        :param db_session: 데이터베이스 비동기 세션
        :param task: 분석 작업 객체
        """
        self.db = db_session
        self.task = task
        self.device_id = task.device_id

    async def _get_all_objects(self) -> Dict[str, Set[str]]:
        """
        해당 장비에 등록된 모든 객체와 그룹의 이름을 조회합니다.
        분석의 대조군이 되는 전체 목록을 생성합니다.
        """
        # 활성화된 모든 네트워크 객체 조회
        net_objects_stmt = select(NetworkObject).where(
            NetworkObject.device_id == self.device_id,
            NetworkObject.is_active == True
        )
        net_objects_result = await self.db.execute(net_objects_stmt)
        net_objects = net_objects_result.scalars().all()
        
        # 모든 네트워크 그룹 조회
        net_groups_stmt = select(NetworkGroup).where(
            NetworkGroup.device_id == self.device_id
        )
        net_groups_result = await self.db.execute(net_groups_stmt)
        net_groups = net_groups_result.scalars().all()
        
        # 활성화된 모든 서비스 객체 조회
        services_stmt = select(Service).where(
            Service.device_id == self.device_id,
            Service.is_active == True
        )
        services_result = await self.db.execute(services_stmt)
        services = services_result.scalars().all()
        
        # 모든 서비스 그룹 조회
        service_groups_stmt = select(ServiceGroup).where(
            ServiceGroup.device_id == self.device_id
        )
        service_groups_result = await self.db.execute(service_groups_stmt)
        service_groups = service_groups_result.scalars().all()
        
        all_objects = {
            "network_objects": {obj.name for obj in net_objects},
            "network_groups": {group.name for group in net_groups},
            "services": {svc.name for svc in services},
            "service_groups": {group.name for group in service_groups}
        }
        
        logger.info(f"총 객체 수 - 네트워크: {len(all_objects['network_objects'])}, 네트워크 그룹: {len(all_objects['network_groups'])}, "
                   f"서비스: {len(all_objects['services'])}, 서비스 그룹: {len(all_objects['service_groups'])}")
        
        return all_objects

    @staticmethod
    def _split(value) -> List[str]:
        return [t.strip() for t in (value or "").split(",") if t.strip()]

    async def _get_group_members(self, model) -> Dict[str, List[str]]:
        rows = (await self.db.execute(select(model.name, model.members).where(model.device_id == self.device_id))).all()
        return {name: self._split(members) for name, members in rows}

    @staticmethod
    def _expand(direct: Set[str], group_members: Dict[str, List[str]]) -> Set[str]:
        """직접 참조된 이름에서 출발해 그룹 멤버를 끝까지(중첩·순환 안전) 따라간 이름 집합."""
        seen: Set[str] = set()
        stack = list(direct)
        while stack:
            name = stack.pop()
            if name in seen:
                continue
            seen.add(name)
            stack.extend(group_members.get(name, ()))
        return seen

    async def _get_referenced_objects(self) -> Dict[str, Set[str]]:
        """
        정책이 참조하는 객체 이름을 모은다.

        - 비활성 정책도 포함한다: 비활성 정책이 쓰는 객체도 장비에서 지울 수 없으므로 '사용 중'이다.
        - 그룹은 멤버를 끝까지 따라간다: 정책이 쓰는 그룹(중첩 그룹 포함)의 멤버도 '사용 중'이다.
        """
        stmt = select(Policy.source, Policy.destination, Policy.service).where(Policy.device_id == self.device_id)
        rows = (await self.db.execute(stmt)).all()

        direct_network: Set[str] = set()
        direct_service: Set[str] = set()
        for source, destination, service in rows:
            direct_network.update(self._split(source))
            direct_network.update(self._split(destination))
            direct_service.update(self._split(service))

        network_names = self._expand(direct_network, await self._get_group_members(NetworkGroup))
        service_names = self._expand(direct_service, await self._get_group_members(ServiceGroup))

        all_objects = await self._get_all_objects()
        referenced = {
            "network_objects": all_objects["network_objects"] & network_names,
            "network_groups": all_objects["network_groups"] & network_names,
            "services": all_objects["services"] & service_names,
            "service_groups": all_objects["service_groups"] & service_names,
        }

        logger.info(f"참조된 객체 수 - 네트워크: {len(referenced['network_objects'])}, 네트워크 그룹: {len(referenced['network_groups'])}, "
                   f"서비스: {len(referenced['services'])}, 서비스 그룹: {len(referenced['service_groups'])}")

        return referenced

    async def analyze(self) -> List[Dict[str, Any]]:
        """
        미참조 객체 분석을 실행합니다.
        
        전체 객체 목록에서 참조된 객체 목록을 차집합 연산하여 
        한 번도 사용되지 않은 객체들만 결과 리스트로 구성합니다.
        """
        logger.info(f"Task ID {self.task.id}에 대한 미참조 객체 분석 시작.")

        all_objects = await self._get_all_objects()
        referenced_objects = await self._get_referenced_objects()
        
        results = []
        
        # [네트워크 객체] 미참조 식별
        for obj_name in all_objects["network_objects"]:
            if obj_name not in referenced_objects["network_objects"]:
                results.append({
                    "object_name": obj_name,
                    "object_type": "network_object",
                    "referenced": False
                })
        
        # [네트워크 그룹] 미참조 식별
        for group_name in all_objects["network_groups"]:
            if group_name not in referenced_objects["network_groups"]:
                results.append({
                    "object_name": group_name,
                    "object_type": "network_group",
                    "referenced": False
                })
        
        # [서비스 객체] 미참조 식별
        for svc_name in all_objects["services"]:
            if svc_name not in referenced_objects["services"]:
                results.append({
                    "object_name": svc_name,
                    "object_type": "service",
                    "referenced": False
                })
        
        # [서비스 그룹] 미참조 식별
        for group_name in all_objects["service_groups"]:
            if group_name not in referenced_objects["service_groups"]:
                results.append({
                    "object_name": group_name,
                    "object_type": "service_group",
                    "referenced": False
                })
        
        logger.info(f"{len(results)}개의 미참조 객체가 발견되었습니다.")
        return results







