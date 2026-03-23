interface Props {
  message?: string;
}

export function EmptyState({ message = 'No active runs' }: Props) {
  return (
    <tr>
      <td colSpan={8} style={{ textAlign: 'center', padding: 32, color: '#6b7280', fontStyle: 'italic' }}>
        {message}
      </td>
    </tr>
  );
}
