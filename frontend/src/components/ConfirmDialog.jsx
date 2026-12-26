import Modal from './Modal'

export default function ConfirmDialog({
  open,
  onClose,
  onConfirm,
  title = 'Confirm action',
  description = 'Are you sure you want to continue?',
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      maxWidthClass="max-w-sm"
      footer={
        <>
          <button
            type="button"
            onClick={onClose}
            className="mj-btn-secondary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            onClick={() => {
              onConfirm?.()
              onClose?.()
            }}
            className="mj-btn-primary rounded-lg px-3 py-1.5 text-xs font-medium cursor-pointer"
          >
            {confirmLabel}
          </button>
        </>
      }
    >
      <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
        {description}
      </p>
    </Modal>
  )
}
