export default function MjLogo({ size = 28, className = '' }) {
  return (
    <img
      src="/mj-logo.png"
      alt="MJ"
      width={size}
      height={size}
      className={`shrink-0 rounded-md object-contain ${className}`}
      style={{
        width: size,
        height: size,
        backgroundColor: '#000000',
      }}
    />
  )
}
