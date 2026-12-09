import { describe, expect, it, vi } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import PythonValueViewer from '~/components/PythonValueViewer.vue'
import JsonValueEditor from '~/components/tasks/JsonValueEditor.vue'
import { isTypedValue, pythonLiteral, typedValue, typedValueHint } from '~/utils/payload'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

const truncated = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '\'abc...', message: 'Cut by Celery.' }
const unreadable = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'unreadable', original: '<Order object at 0x10>', message: 'Not a value.' }

describe('typed values', () => {
  it('recognises exactly the backend\'s shape', () => {
    expect(isTypedValue({ __type__: 'datetime', __value__: '2024-01-02T00:00:00' })).toBe(true)
    expect(isTypedValue({ __type__: 'datetime', __value__: 'x', extra: 1 })).toBe(false)
    expect(isTypedValue({ __type__: 'set', __value__: 'x' })).toBe(false)
    expect(isTypedValue(['datetime'])).toBe(false)
  })

  it('writes Python for the send_task snippet', () => {
    expect(pythonLiteral([typedValue('uuid', '6f1c3f0e-1d2b-4c5a-9e8f-0a1b2c3d4e5f'), typedValue('decimal', '1.10'), null, true]))
      .toBe('[uuid.UUID("6f1c3f0e-1d2b-4c5a-9e8f-0a1b2c3d4e5f"), decimal.Decimal("1.10"), None, True]')
    expect(pythonLiteral({ at: typedValue('datetime', '2024-01-02T00:00:00'), raw: typedValue('bytes', 'hi') }))
      .toBe('{"at": datetime.datetime.fromisoformat("2024-01-02T00:00:00"), "raw": "hi".encode()}')
  })

  it('hints at text that does not look like the type, and accepts the usual forms', () => {
    expect(typedValueHint('datetime', '2024-01-02T03:04:05+00:00')).toBeNull()
    expect(typedValueHint('datetime', '2024-01-02 03:04:05.123Z')).toBeNull()
    expect(typedValueHint('date', '2024-01-02')).toBeNull()
    expect(typedValueHint('uuid', '{6F1C3F0E-1D2B-4C5A-9E8F-0A1B2C3D4E5F}')).toBeNull()
    expect(typedValueHint('decimal', '-1_000.50')).toBeNull()
    expect(typedValueHint('decimal', 'NaN')).toBeNull()
    expect(typedValueHint('uuid', 'not-a-uuid')).toMatch(/does not look like a uuid/)
    expect(typedValueHint('datetime', 'tomorrow')).toMatch(/does not look like a datetime/)
    expect(typedValueHint('decimal', '')).toMatch(/decimal/)
    expect(typedValueHint('bytes', '')).toBeNull()
  })
})

describe('PythonValueViewer with typed values and markers', () => {
  it('shows a typed value as its value and type', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: [typedValue('datetime', '2024-01-02T00:00:00'), typedValue('bytes', 'hi')], title: 'args', copyKey: 'a' },
    })
    expect(wrapper.text()).toContain('2024-01-02T00:00:00')
    expect(wrapper.text()).toContain('b"hi"')
    expect(wrapper.findAll('[data-testid="typed-value-type"]').map(node => node.text())).toEqual(['datetime', 'bytes'])
    expect(wrapper.text()).not.toContain('__type__')
  })

  it('shows why a value is missing and the text Celery reported', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: { note: truncated, order: unreadable }, title: 'kwargs', copyKey: 'k' },
    })
    const labels = wrapper.findAll('[data-testid="payload-placeholder"]').map(node => node.text())
    expect(labels).toEqual(['cut off by Celery', 'not readable'])
    expect(wrapper.text()).toContain('<Order object at 0x10>')
    expect(wrapper.text()).toContain('kwargs truncated before reaching Kanchi')
  })

  it('shows unreadable keyword arguments as one marker, not its fields', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: unreadable, title: 'kwargs', copyKey: 'k' },
    })
    expect(wrapper.find('[data-testid="payload-placeholder"]').text()).toBe('not readable')
    expect(wrapper.text()).toContain('kwargs: some values could not be read')
    expect(wrapper.text()).not.toContain('__kanchi_placeholder__')
  })
})

describe('JsonValueEditor with typed values and markers', () => {
  it('edits a typed value as text and sends back the backend\'s shape', async () => {
    const wrapper = await mountSuspended(JsonValueEditor, {
      props: { modelValue: typedValue('datetime', '2024-01-02T00:00:00'), path: '$[0]', label: 0 },
    })
    expect((wrapper.find('select').element as HTMLSelectElement).value).toBe('datetime')
    await wrapper.find('input[aria-label="datetime value"]').setValue('2025-06-07T08:09:10')
    expect(wrapper.emitted('update:modelValue')!.at(-1)).toEqual([{ __type__: 'datetime', __value__: '2025-06-07T08:09:10' }])
  })

  it('turns a string into a typed value, keeping its text', async () => {
    const wrapper = await mountSuspended(JsonValueEditor, {
      props: { modelValue: '6f1c3f0e-1d2b-4c5a-9e8f-0a1b2c3d4e5f', path: '$.id', label: 'id' },
    })
    await wrapper.find('select').setValue('uuid')
    expect(wrapper.emitted('update:modelValue')!.at(-1)).toEqual([{ __type__: 'uuid', __value__: '6f1c3f0e-1d2b-4c5a-9e8f-0a1b2c3d4e5f' }])
  })

  it('warns about text that does not look like the type', async () => {
    const wrapper = await mountSuspended(JsonValueEditor, {
      props: { modelValue: typedValue('uuid', 'nope'), path: '$[0]', label: 0 },
    })
    expect(wrapper.find('[data-testid="typed-value-hint"]').text()).toMatch(/does not look like a uuid/)
  })

  it('shows a marker as a value to replace, with Celery\'s text', async () => {
    const wrapper = await mountSuspended(JsonValueEditor, {
      props: { modelValue: unreadable, path: '$[1]', label: 1, issuePaths: ['$[1]'] },
    })
    expect(wrapper.find('[data-testid="editor-placeholder"]').text()).toContain('not readable')
    expect(wrapper.find('[data-testid="editor-placeholder"]').text()).toContain('<Order object at 0x10>')
    expect(wrapper.text()).toContain('Replace this value')
    await wrapper.find('select').setValue('number')
    expect(wrapper.emitted('update:modelValue')!.at(-1)).toEqual([0])
  })
})
