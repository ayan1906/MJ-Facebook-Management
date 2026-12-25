export default function HomePage() {
  const appName = import.meta.env.VITE_APP_NAME || 'AI Page Manager'

  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-900 p-6">
      <div className="max-w-md w-full rounded-xl border border-slate-200 bg-white p-8 shadow-sm text-center">
        <h1 className="text-2xl font-semibold tracking-tight">{appName}</h1>
        <p className="mt-2 text-sm text-slate-600">
          Frontend workspace initialized.
        </p>
      </div>
    </main>
  )
}
