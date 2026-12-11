from app.models.device import Device
from app.core.executors import IO_EXECUTOR
from app.core.security import decrypt
from app.services.firewall.exceptions import FirewallAuthenticationError, FirewallTimeoutError
from app.services.firewall.factory import FirewallCollectorFactory
import asyncio


def _failure_message(error: Exception) -> str:
    if isinstance(error, FirewallAuthenticationError):
        return f"인증 실패: {error}"
    if isinstance(error, FirewallTimeoutError):
        return f"응답 시간 초과: {error}"
    return f"연결 오류: {error}"


async def test_device_connection(device: Device) -> dict:
    """
    Tests the connection to a device by creating a collector and attempting to connect.
    """
    try:
        decrypted_password = decrypt(device.password)
    except Exception:
        # Mock 벤더는 복호화 실패 시 원문 비밀번호 사용 허용 (테스트 편의)
        if (device.vendor or "").lower() == "mock":
            decrypted_password = device.password
        else:
            return {"status": "failure", "message": "저장된 비밀번호를 복호화하지 못했습니다. 장비 정보에서 비밀번호를 다시 입력하세요."}

    try:
        collector = FirewallCollectorFactory.get_collector(
            source_type=device.vendor.lower(),
            hostname=device.ip_address,
            username=device.username,
            password=decrypted_password,
        )

        loop = asyncio.get_running_loop()
        if await loop.run_in_executor(IO_EXECUTOR, collector.connect):
            await loop.run_in_executor(IO_EXECUTOR, collector.disconnect)
            return {"status": "success", "message": "연결에 성공했습니다."}
        else:
            return {"status": "failure", "message": "장비에 연결하지 못했습니다."}
    except Exception as e:
        return {"status": "failure", "message": _failure_message(e)}
