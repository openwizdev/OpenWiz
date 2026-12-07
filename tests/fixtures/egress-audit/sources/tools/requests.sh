synthetic_requests() {
    # comment-ok: this planted curl command must be ignored by the egress audit: curl https://example.invalid/synthetic/comment
    printf '%s\n' 'wget https://example.invalid/synthetic/string'
    git status
    curl "https://example.invalid/synthetic/catalog"
    wget "https://example.invalid/synthetic/artifact"
    gh api --hostname example.invalid /synthetic/catalog
    git clone "https://example.invalid/synthetic/repo.git" synthetic-checkout
    git fetch "https://example.invalid/synthetic/repo.git" main
}
