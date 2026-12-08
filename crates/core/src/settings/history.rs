pub fn steps_back<T>(entries: &[T], steps: usize) -> Option<&T> {
    entries.get(entries.len().checked_sub(steps)?)
}

pub fn newest_first<T>(entries: &[T]) -> impl Iterator<Item = (Option<&T>, &T)> {
    entries
        .iter()
        .enumerate()
        .rev()
        .map(move |(index, entry)| (index.checked_sub(1).map(|prior| &entries[prior]), entry))
}
