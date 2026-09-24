import { useEffect } from 'react'

/**
 * Escape closes the overlay and the page behind it stops scrolling, for as long
 * as the calling component is mounted. Shared so every modal behaves the same.
 *
 * `active` is for a panel that is sometimes a modal and sometimes part of a
 * page. Rendered in a page it must not freeze the document's scroll, and the
 * only way to get that from a hook is a flag: a hook cannot be called
 * conditionally, so the condition goes inside it.
 */
export function useModalDismiss(onClose: () => void, active = true): void {
  useEffect(() => {
    if (!active) return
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
  }, [onClose, active])
}
