<template>
  <section class="border border-slate-200 bg-white">
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 p-2">
      <div class="flex items-center gap-1" role="tablist" aria-label="正文编辑模式">
        <button v-for="item in modes" :key="item.value" type="button" :class="modeClass(item.value)" @click="switchMode(item.value)">
          <component :is="item.icon" class="h-4 w-4" /> {{ item.label }}
        </button>
      </div>
      <span class="text-xs text-slate-500">{{ byteSize }} / 2 MB</span>
    </div>

    <div v-if="mode === 'rich' && editor" class="border-b border-slate-200 bg-white p-2">
      <div class="flex flex-wrap gap-1">
        <ToolButton title="撤销" :disabled="disabled || !editor.can().undo()" @click="editor.chain().focus().undo().run()"><Undo2 /></ToolButton>
        <ToolButton title="重做" :disabled="disabled || !editor.can().redo()" @click="editor.chain().focus().redo().run()"><Redo2 /></ToolButton>
        <ToolButton title="粗体" :active="editor.isActive('bold')" :disabled="disabled" @click="editor.chain().focus().toggleBold().run()"><Bold /></ToolButton>
        <ToolButton title="斜体" :active="editor.isActive('italic')" :disabled="disabled" @click="editor.chain().focus().toggleItalic().run()"><Italic /></ToolButton>
        <ToolButton title="下划线" :active="editor.isActive('underline')" :disabled="disabled" @click="editor.chain().focus().toggleUnderline().run()"><UnderlineIcon /></ToolButton>
        <select class="h-8 border border-slate-300 bg-white px-2 text-xs" :disabled="disabled" @change="setBlock($event.target.value)">
          <option value="paragraph">正文</option><option value="2">标题 2</option><option value="3">标题 3</option>
        </select>
        <ToolButton title="无序列表" :active="editor.isActive('bulletList')" :disabled="disabled" @click="editor.chain().focus().toggleBulletList().run()"><List /></ToolButton>
        <ToolButton title="有序列表" :active="editor.isActive('orderedList')" :disabled="disabled" @click="editor.chain().focus().toggleOrderedList().run()"><ListOrdered /></ToolButton>
        <ToolButton title="左对齐" :active="editor.isActive({ textAlign: 'left' })" :disabled="disabled" @click="editor.chain().focus().setTextAlign('left').run()"><AlignLeft /></ToolButton>
        <ToolButton title="居中" :active="editor.isActive({ textAlign: 'center' })" :disabled="disabled" @click="editor.chain().focus().setTextAlign('center').run()"><AlignCenter /></ToolButton>
        <ToolButton title="右对齐" :active="editor.isActive({ textAlign: 'right' })" :disabled="disabled" @click="editor.chain().focus().setTextAlign('right').run()"><AlignRight /></ToolButton>
        <label class="relative flex h-8 w-8 cursor-pointer items-center justify-center border border-slate-300" title="文字颜色">
          <Palette class="h-4 w-4" /><input class="absolute inset-0 opacity-0" type="color" :disabled="disabled" @input="editor.chain().focus().setColor($event.target.value).run()">
        </label>
        <ToolButton title="链接" :disabled="disabled" @click="setLink"><Link2 /></ToolButton>
        <ToolButton title="图片" :disabled="disabled" @click="$emit('request-image')"><ImageIcon /></ToolButton>
        <ToolButton title="插入表格" :disabled="disabled" @click="editor.chain().focus().insertTable({ rows: 3, cols: 4, withHeaderRow: true }).run()"><Table2 /></ToolButton>
        <ToolButton title="增加一行" :disabled="disabled || !editor.isActive('table')" @click="editor.chain().focus().addRowAfter().run()"><Rows3 /></ToolButton>
        <ToolButton title="增加一列" :disabled="disabled || !editor.isActive('table')" @click="editor.chain().focus().addColumnAfter().run()"><Columns3 /></ToolButton>
        <ToolButton title="删除行" :disabled="disabled || !editor.isActive('table')" @click="editor.chain().focus().deleteRow().run()"><Trash2 /></ToolButton>
        <ToolButton title="删除列" :disabled="disabled || !editor.isActive('table')" @click="editor.chain().focus().deleteColumn().run()"><Trash2 /></ToolButton>
        <ToolButton title="清除格式" :disabled="disabled" @click="editor.chain().focus().unsetAllMarks().clearNodes().run()"><Eraser /></ToolButton>
      </div>
    </div>

    <EditorContent v-show="mode === 'rich'" :editor="editor" class="handover-editor" />
    <div v-show="mode === 'source'" ref="sourceHost" class="handover-source" />
  </section>
</template>

<script setup>
import { computed, h, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Underline from '@tiptap/extension-underline'
import { TextStyle } from '@tiptap/extension-text-style'
import Color from '@tiptap/extension-color'
import TextAlign from '@tiptap/extension-text-align'
import Link from '@tiptap/extension-link'
import Image from '@tiptap/extension-image'
import { Table } from '@tiptap/extension-table'
import TableRow from '@tiptap/extension-table-row'
import TableHeader from '@tiptap/extension-table-header'
import TableCell from '@tiptap/extension-table-cell'
import { Compartment, EditorState } from '@codemirror/state'
import { EditorView, keymap, lineNumbers, highlightActiveLine } from '@codemirror/view'
import { defaultKeymap, history, historyKeymap } from '@codemirror/commands'
import { html as htmlLanguage } from '@codemirror/lang-html'
import { AlignCenter, AlignLeft, AlignRight, Bold, Braces, Columns3, Eraser, Image as ImageIcon, Italic, Link2, List, ListOrdered, Palette, Rows3, Table2, Trash2, Underline as UnderlineIcon, Undo2, Redo2, Type } from 'lucide-vue-next'

const props = defineProps({ modelValue: { type: String, default: '' }, disabled: Boolean })
const emit = defineEmits(['update:modelValue', 'request-image'])
const mode = ref('rich')
const sourceHost = ref(null)
let sourceView
let syncing = false
const editableCompartment = new Compartment()

const ToolButton = (props, { slots, emit: componentEmit }) => h('button', {
  type: 'button', title: props.title, disabled: props.disabled,
  class: ['flex h-8 w-8 items-center justify-center border text-slate-600 transition disabled:text-slate-300', props.active ? 'border-teal-400 bg-teal-50 text-teal-700' : 'border-slate-300 bg-white hover:bg-slate-50'],
  onClick: () => componentEmit('click'),
}, slots.default?.().map(node => h(node.type, { class: 'h-4 w-4' })))
ToolButton.props = ['title', 'disabled', 'active']
ToolButton.emits = ['click']

const editor = useEditor({
  content: props.modelValue,
  editable: !props.disabled,
  extensions: [StarterKit, Underline, TextStyle, Color, TextAlign.configure({ types: ['heading', 'paragraph'] }), Link.configure({ openOnClick: false }), Image.configure({ allowBase64: false }), Table.configure({ resizable: true }), TableRow, TableHeader, TableCell],
  editorProps: { attributes: { class: 'min-h-[420px] px-5 py-4 focus:outline-none' }, transformPastedHTML: cleanPastedHtml },
  onUpdate: ({ editor: instance }) => { if (!syncing) emit('update:modelValue', instance.getHTML()) },
})

const modes = [{ value: 'rich', label: '富文本', icon: Type }, { value: 'source', label: 'HTML', icon: Braces }]
const byteSize = computed(() => `${(new Blob([props.modelValue]).size / 1024).toFixed(1)} KB`)
const modeClass = value => ['flex h-8 items-center gap-1.5 border px-3 text-xs font-semibold', mode.value === value ? 'border-teal-400 bg-teal-50 text-teal-700' : 'border-slate-300 bg-white text-slate-600']

watch(() => props.modelValue, value => {
  if (editor.value && editor.value.getHTML() !== value) { syncing = true; editor.value.commands.setContent(value || '', false); syncing = false }
  if (sourceView && sourceView.state.doc.toString() !== value) sourceView.dispatch({ changes: { from: 0, to: sourceView.state.doc.length, insert: value || '' } })
})
watch(() => props.disabled, value => {
  editor.value?.setEditable(!value)
  sourceView?.dispatch({ effects: editableCompartment.reconfigure(EditorView.editable.of(!value)) })
})

onMounted(() => {
  sourceView = new EditorView({
    parent: sourceHost.value,
    state: EditorState.create({ doc: props.modelValue, extensions: [lineNumbers(), highlightActiveLine(), history(), htmlLanguage(), keymap.of([...defaultKeymap, ...historyKeymap]), editableCompartment.of(EditorView.editable.of(!props.disabled)), EditorView.updateListener.of(update => { if (update.docChanged && mode.value === 'source') emit('update:modelValue', update.state.doc.toString()) })] }),
  })
})
onBeforeUnmount(() => sourceView?.destroy())

function switchMode(next) {
  if (next === mode.value) return
  if (next === 'rich') {
    const value = sourceView.state.doc.toString()
    syncing = true; editor.value.commands.setContent(value, false); syncing = false; emit('update:modelValue', editor.value.getHTML())
  } else if (sourceView.state.doc.toString() !== editor.value.getHTML()) {
    sourceView.dispatch({ changes: { from: 0, to: sourceView.state.doc.length, insert: editor.value.getHTML() } })
  }
  mode.value = next
}
function setBlock(value) { value === 'paragraph' ? editor.value.chain().focus().setParagraph().run() : editor.value.chain().focus().toggleHeading({ level: Number(value) }).run() }
function setLink() {
  const current = editor.value.getAttributes('link').href || ''
  const href = window.prompt('链接地址', current)
  if (href === null) return
  href ? editor.value.chain().focus().extendMarkRange('link').setLink({ href }).run() : editor.value.chain().focus().unsetLink().run()
}
function cleanPastedHtml(value) {
  const doc = new DOMParser().parseFromString(value, 'text/html')
  doc.querySelectorAll('script,iframe,object,embed,form,style,meta,link').forEach(node => node.remove())
  doc.querySelectorAll('*').forEach(node => [...node.attributes].forEach(attr => { if (attr.name.startsWith('on') || ['class', 'id'].includes(attr.name)) node.removeAttribute(attr.name) }))
  return doc.body.innerHTML
}
</script>

<style scoped>
.handover-editor { overflow-x: auto; }
.handover-editor :deep(.ProseMirror) { min-width: 680px; color: #172033; line-height: 1.7; overflow-wrap: anywhere; }
@media (max-width: 760px) { .handover-editor :deep(.ProseMirror) { min-width: 100%; } }
.handover-editor :deep(table) { border-collapse: collapse; table-layout: fixed; width: 100%; }
.handover-editor :deep(td), .handover-editor :deep(th) { border: 1px solid #cbd5e1; min-width: 80px; padding: 7px; vertical-align: top; }
.handover-editor :deep(th) { background: #f8fafc; text-align: left; }
.handover-source { min-height: 460px; }
.handover-source :deep(.cm-editor) { min-height: 460px; font-size: 13px; }
.handover-source :deep(.cm-scroller) { overflow: auto; }
</style>
