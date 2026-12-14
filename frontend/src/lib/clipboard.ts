import { toast } from 'sonner'

// HTTP(비보안 컨텍스트)로 접속한 경우 navigator.clipboard 자체가 존재하지 않아
// execCommand 폴백이 필요하다. 이 버튼은 Radix Dialog(포커스 트랩) 안에 있으므로
// 새 엘리먼트에 focus()를 주는 방식(hidden textarea + select)은 Dialog의 FocusScope가
// 포커스를 모달 안으로 되돌리면서 execCommand가 의도한 텍스트가 아닌 걸 복사해간다
// (반환값은 true라 토스트는 성공으로 뜨지만 실제 클립보드는 달라짐).
// 포커스를 전혀 바꾸지 않도록 copy 이벤트를 가로채 clipboardData를 직접 주입한다.
function legacyCopy(text: string): boolean {
  const handler = (e: ClipboardEvent) => {
    e.preventDefault()
    e.clipboardData?.setData('text/plain', text)
  }
  document.addEventListener('copy', handler)
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  } finally {
    document.removeEventListener('copy', handler)
  }
  return ok
}

/** 클립보드에 복사하고 결과를 토스트로 알린다. HTTP 접속(비보안 컨텍스트)·대화상자 안에서도 동작한다. */
export async function copyText(text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else if (!legacyCopy(text)) {
      throw new Error('clipboard unavailable')
    }
    toast.success('복사되었습니다')
  } catch {
    toast.error('복사에 실패했습니다. 브라우저 클립보드 권한을 확인해주세요.')
  }
}
