import { useEffect } from 'react'

/**
 * Escape closes the overlay and the page behind it stops scrolling, for as long
 * as the calling component is mounted. Shared so every modal behaves the same.
 */
export function useModalDismiss(onClose: () => void): void {
  useEffect(() => {
    const { overflow } = document.body.style
    document.body.style.overflow = 'hidden'

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = overflow
    }
  }, [onClose])
}
