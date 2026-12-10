# app/services/deletion_workflow/processors/mis_id_adder.py
"""
MIS ID 추가 프로세서 (Task 3).
fpat/fpat/policy_deletion_processor/processors/mis_id_adder.py 이식.
"""

import io
import logging
import pandas as pd

from .base_processor import BaseProcessor

logger = logging.getLogger(__name__)


def read_mis_csv(path: str) -> pd.DataFrame:
    """MIS CSV를 인코딩에 상관없이 읽는다.

    UTF-8(BOM 포함)·CP949 외에 엑셀 '유니코드 텍스트'(UTF-16)도 받고, 어느 것으로도 안 읽히면
    (깨진 바이트가 섞인 파일) 그 글자만 대체 문자로 바꿔 읽는다 — 매핑에 쓰는 ruleset_id·mis_id는
    영숫자라 영향이 없다. 예전에는 UTF-8·CP949만 시도해 'cp949' 디코딩 오류로 Task 5가 실패했다.
    """
    with open(path, 'rb') as f:
        raw = f.read()
    encodings = ['utf-16'] if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else ['utf-8-sig', 'cp949']
    for enc in encodings:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode('utf-8', errors='replace')
        logger.warning("MIS CSV의 인코딩을 판별하지 못해 읽을 수 없는 글자는 대체 문자로 바꿔 읽었습니다.")
    return pd.read_csv(io.StringIO(text))


class MisIdAdder(BaseProcessor):
    """CSV에서 MIS ID를 읽어 정책 파일에 추가하는 클래스"""

    def run(self, file_manager, **kwargs) -> bool:
        return self.add_mis_id(file_manager)

    def add_mis_id(self, file_manager) -> bool:
        try:
            file = file_manager.select_files()
            if not file:
                return False

            csv_extension = self.config.get('file_extensions.csv', '.csv')
            mis_file = file_manager.select_files(csv_extension)
            if not mis_file:
                return False

            rule_df = pd.read_excel(file)
            mis_df = read_mis_csv(mis_file)

            mis_df_unique = mis_df.drop_duplicates(subset=['ruleset_id'], keep='first')
            mis_id_map = mis_df_unique.set_index(mis_df_unique['ruleset_id'].astype(str))['mis_id']

            total = len(rule_df)
            updated_count = 0

            for idx, row in rule_df.iterrows():
                print(f"\rMIS ID 업데이트 중: {idx + 1}/{total}", end='', flush=True)
                ruleset_id = str(row['Ruleset ID'])
                current_mis_id = row['MIS ID']
                if (pd.isna(current_mis_id) or current_mis_id == '') and ruleset_id in mis_id_map:
                    rule_df.at[idx, 'MIS ID'] = mis_id_map.get(ruleset_id)
                    updated_count += 1
            print()

            def clean_illegal_chars(val):
                if isinstance(val, str):
                    return "".join(c for c in val if c.isprintable() or c in "\t\n\r")
                return val

            rule_df = rule_df.map(clean_illegal_chars)

            new_file_name = file_manager.update_version(file)
            rule_df.to_excel(new_file_name, index=False, engine='openpyxl')
            logger.info(f"MIS ID {updated_count}개 추가 완료: '{new_file_name}'")
            return True
        except Exception as e:
            logger.exception(f"MIS ID 추가 중 오류: {e}")
            return False
