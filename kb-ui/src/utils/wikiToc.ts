import type { WikiTreeNode, WikiTocGroup, WikiTocLeaf, WikiTocSnapshotResolved } from '@/types/artifacts'
import { t } from '@/locales/t'

type Leaf = { type: 'page'; node_id: string }

export function newTocId(): string {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
}

export function newTocGroup<T>(title: string): WikiTocGroup<T> {
  return { type: 'group', node_id: newTocId(), title, children: [] }
}

export function legacyTocNodes(sections: WikiTocSnapshotResolved[]): WikiTreeNode<WikiTocLeaf>[] {
  return sections.map(({ section_title, page_keys }, i) => ({
    type: 'group', node_id: `legacy-group-${i}`, title: section_title || t('artifacts.utils.unnamedGroup'),
    children: page_keys.map((page_key, j) => ({ type: 'page', node_id: `legacy-page-${i}-${j}`, page_key })),
  }))
}

export function tocLeaves<T extends Leaf>(nodes: WikiTreeNode<T>[]): T[] {
  return nodes.flatMap(node => node.type === 'group' ? tocLeaves(node.children) : [node])
}

function locate<T extends Leaf>(nodes: WikiTreeNode<T>[], id: string): {
  nodes: WikiTreeNode<T>[]; index: number; node: WikiTreeNode<T>
} | undefined {
  for (const [index, node] of nodes.entries()) {
    if (node.node_id === id) return { nodes, index, node }
    if (node.type === 'group') {
      const match = locate(node.children, id)
      if (match) return match
    }
  }
}

export function moveTocNode<T extends Leaf>(nodes: WikiTreeNode<T>[], id: string,
  targetId: string, position: 'before' | 'after' | 'inside'): boolean {
  const source = locate(nodes, id)
  const target = locate(nodes, targetId)
  if (!source || !target || id === targetId ||
      (source.node.type === 'group' && locate(source.node.children, targetId))) return false
  if (position === 'inside' && target.node.type !== 'group') return false
  source.nodes.splice(source.index, 1)
  if (position === 'inside' && target.node.type === 'group') target.node.children.push(source.node)
  else target.nodes.splice(target.nodes.indexOf(target.node) + (position === 'after' ? 1 : 0), 0, source.node)
  return true
}

