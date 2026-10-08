// Resolve a user id to the member's display name, falling back to email and
// then the raw id. Shared by the approvals table and the overview.
export type MemberLike = {
  user: { id: string; name?: string | null; email?: string | null };
};

export function memberName(
  members: readonly MemberLike[] | null | undefined,
  userId: string,
): string {
  const member = (members ?? []).find(
    (candidate) => candidate.user.id === userId,
  );
  return member?.user.name || member?.user.email || userId;
}
