import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'

interface Props {
  children: ReactNode
}

interface State {
  error: Error | null
}

/**
 * 라우트 레벨 렌더 에러 폴백.
 * 렌더 중 예외가 발생해도 화이트스크린 대신 복구 UI를 보여준다.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[ErrorBoundary]', error, info.componentStack)
  }

  handleReload = () => {
    this.setState({ error: null })
    window.location.reload()
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex flex-col items-center justify-center min-h-[60vh] px-8 text-center">
          <div className="p-4 bg-status-danger-bg rounded-full mb-4">
            <AlertTriangle className="w-7 h-7 text-ds-error" />
          </div>
          <p className="text-sm font-semibold text-ds-on-surface">화면을 표시하는 중 오류가 발생했습니다.</p>
          <p className="text-xs text-ds-on-surface-variant mt-1 max-w-md break-all">
            {this.state.error.message}
          </p>
          <Button
            variant="outline"
            className="mt-4"
            onClick={this.handleReload}
          >
            <RefreshCw className="w-3.5 h-3.5" />
            새로고침
          </Button>
        </div>
      )
    }
    return this.props.children
  }
}
