# app/services/deletion_workflow/core/workspace_runner.py
"""
API 환경에서 파이프라인 프로세서를 실행하기 위한 워크스페이스 러너.

CLI 프로세서들은 현재 작업 디렉토리(CWD) 기준으로 파일을 읽고 씁니다.
API 환경에서는 요청별 임시 디렉토리를 CWD로 설정하여 격리합니다.
동시 실행 시 chdir 충돌을 막기 위해 threading.Lock을 사용합니다.
"""

import os
import shutil
import logging
import tempfile
import threading
from datetime import date
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# 전역 lock: os.chdir은 프로세스 전역이므로 한 번에 하나의 작업만 실행
_workspace_lock = threading.Lock()

_PROCESSOR_LOGGER = "app.services.deletion_workflow.processors"


class _ReasonCollector(logging.Handler):
    """프로세서가 False로 실패할 때 이유를 보여주려고 실행 중 남긴 경고/오류 문구를 모은다."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.messages: List[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


class WorkspaceRunner:
    """
    임시 디렉토리에서 프로세서를 실행하고 결과 파일 목록을 반환합니다.

    사용 예::

        runner = WorkspaceRunner(config_path="/path/to/fpat.yaml")
        result_files = runner.run_task(task_id=1, input_files=[b"...excel bytes..."], filenames=["policy.xlsx"])
    """

    def __init__(
        self,
        config_path: Optional[str] = None,
        config_dict: Optional[dict] = None,
        reference_date: Optional[date] = None,
    ):
        self.config_path = config_path
        self.config_dict = config_dict
        self.reference_date = reference_date

    def run_task(
        self,
        task_id: int,
        input_files: List[bytes],
        filenames: List[str],
        **extra_kwargs,
    ) -> List[Tuple[str, bytes]]:
        """
        임시 워크스페이스에서 단일 태스크를 실행합니다.

        Args:
            task_id: 실행할 태스크 번호 (1-14)
            input_files: 업로드된 파일 바이트 목록
            filenames: 각 파일의 원본 파일명 목록
            **extra_kwargs: 프로세서 kwargs 오버라이드 (예: vendor='secui')

        Returns:
            (파일명, 파일 내용 bytes) 튜플 목록.
            임시 디렉토리 삭제 전에 내용을 읽어 반환합니다.
        """
        # TemporaryDirectory 대신 mkdtemp + 명시적 cleanup 사용.
        # Windows에서 TemporaryDirectory.__exit__ → shutil.rmtree 중
        # xlsx 파일 락(WinError 267/5)이 전파되는 것을 방지한다.
        tmpdir = tempfile.mkdtemp()
        try:
            # 업로드 파일을 워크스페이스에 저장
            # os.path.basename: Windows에서 full-path 파일명이 넘어오는 경우 방어
            safe_filenames = [os.path.basename(name) for name in filenames]
            for content, safe_name in zip(input_files, safe_filenames):
                dest = os.path.join(tmpdir, safe_name)
                with open(dest, 'wb') as f:
                    f.write(content)
                logger.debug(f"워크스페이스 파일 저장: {dest}")

            output_paths = self._execute_in_dir(tmpdir, task_id, safe_filenames, extra_kwargs)

            # 임시 디렉토리 삭제 전에 파일 내용 읽기
            results: List[Tuple[str, bytes]] = []
            for path in output_paths:
                with open(path, 'rb') as f:
                    results.append((os.path.basename(path), f.read()))

            return results
        finally:
            # ignore_errors=True: Windows 파일 락으로 삭제 실패해도 예외 전파 안 함
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _execute_in_dir(
        self,
        workspace: str,
        task_id: int,
        filenames: List[str],
        extra_kwargs: dict,
    ) -> List[str]:
        """지정된 디렉토리를 CWD로 설정하고 프로세서를 실행합니다."""
        from .config_manager import ConfigManager
        from .pipeline import TaskRegistry
        from ..utils.file_manager import FileManager
        from ..utils.excel_manager import ExcelManager

        with _workspace_lock:
            # Lock 안에서 캡처해야 다른 스레드의 chdir과 레이스 없음
            original_cwd = os.getcwd()
            try:
                os.chdir(workspace)

                config = ConfigManager(config_path=self.config_path, config_dict=self.config_dict, reference_date=self.reference_date)
                file_manager = FileManager(config)
                excel_manager = ExcelManager(config)
                file_manager.set_forced_files(list(filenames))

                info = TaskRegistry.get_processor_info(task_id)
                if not info:
                    raise ValueError(f"유효하지 않은 태스크 번호: {task_id}")

                processor_class = info["class"]
                kwargs = info["kwargs"].copy()
                kwargs.update(extra_kwargs)

                if processor_class.__name__ == 'NotificationClassifier':
                    kwargs["excel_manager"] = excel_manager

                processor = processor_class(config)

                # 실행 전 파일 목록 스냅샷
                before = set(os.listdir(workspace))

                reasons = _ReasonCollector()
                plogger = logging.getLogger(_PROCESSOR_LOGGER)
                plogger.addHandler(reasons)
                try:
                    success = processor.run(file_manager, **kwargs)
                finally:
                    plogger.removeHandler(reasons)

                if not success:
                    # 이유가 남지 않는 실패(입력 파일 부족 등)도 무엇을 받았는지는 보여준다.
                    reason = (f" — {reasons.messages[-1]}" if reasons.messages
                              else f" — 입력 파일이 부족하거나 형식이 맞지 않을 수 있습니다 (받은 파일: {', '.join(filenames) or '없음'})")
                    raise RuntimeError(f"Task {task_id} 실행 실패{reason}")

                # 새로 생성된 파일 탐지
                after = set(os.listdir(workspace))
                new_files = sorted(after - before)
                output_paths = [os.path.join(workspace, f) for f in new_files
                                if not f.startswith('.')]

                logger.info(f"Task {task_id} 완료 — 출력 파일: {new_files}")
                return output_paths

            finally:
                try:
                    os.chdir(original_cwd)
                except OSError:
                    # original_cwd가 삭제된 경우(이전 임시 디렉토리) 홈 디렉토리로 fallback
                    os.chdir(os.path.expanduser('~'))
