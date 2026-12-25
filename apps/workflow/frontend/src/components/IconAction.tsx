import React, { useState } from 'react'

type ActionProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { label: string }

export function IconAction({ label, className = '', children, onClick, ...props }: ActionProps) {
  const [dismissed, setDismissed] = useState(false)
  return (
    <button type="button" aria-label={label} className={`tool icon-action ${className}`}
      onClick={event => {
        setDismissed(true)
        onClick?.(event)
      }}
      onPointerLeave={() => setDismissed(false)} onBlur={() => setDismissed(false)}
      onKeyDown={e => { if (e.key === 'Escape') setDismissed(true) }} {...props}>
      {children}
      {!dismissed && <span className="action-tip" aria-hidden="true">{label}</span>}
    </button>
  )
}
