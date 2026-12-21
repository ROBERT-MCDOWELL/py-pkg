// A build job's files into this repository's releases as soon as they are built, without waiting for the other runners
// (server.yml: the packages, torch.yml: the wheels). Run with actions/github-script, on any runner: its Node, no gh or
// python3 needed. Each file goes up as <name>.part, then takes the place of the asset of the same name, so a download
// never misses it while a runner uploads (minutes from a home connection). A file that fails is tried again a minute
// later, 3 times in all; a .part whose sha256 is the file's (an attempt cut off after its upload) is used as it is.
//   files    paths of the files
//   release  the release tag of a file name: server.yml the project's, torch.yml its package's (torch-2.14.1+... torch)
//   skip     a file already in its release stays as it is (torch.yml without force: a wheel's name is its version)
//   wait     ms between the attempts of a file
const crypto = require('crypto')
const fs = require('fs')
const path = require('path')

const ATTEMPTS = 3

module.exports = async ({github, context, core}, files, {release, skip = false, wait = 60000}) => {
    const {owner, repo} = context.repo
    const ids = {}
    const assets = async (tag) => {
        ids[tag] ??= (await github.rest.repos.getReleaseByTag({owner, repo, tag})).data.id
        return github.paginate(github.rest.repos.listReleaseAssets, {owner, repo, release_id: ids[tag], per_page: 100})
    }
    const drop = async (asset) => {
        if (asset) await github.rest.repos.deleteReleaseAsset({owner, repo, asset_id: asset.id})
    }
    const uploaded = []
    const failed = []
    for (const file of files) {
        const name = path.basename(file)
        const tag = release(name)
        let data = null
        let sha = null
        for (let attempt = 1; ; attempt++) {
            try {
                let have = await assets(tag)
                if (skip && have.some(a => a.name === name)) {
                    core.info(`already in ${tag}: ${name}`)
                    break
                }
                data ??= fs.readFileSync(file)
                sha ??= crypto.createHash('sha256').update(data).digest('hex')
                let part = have.find(a => a.name === `${name}.part`)
                if (!part || part.state !== 'uploaded' || part.digest !== `sha256:${sha}`) {
                    // one an attempt or a run left behind: an upload cut off stays as a "starter" asset
                    await drop(part)
                    core.info(`uploading ${name} to ${tag}: ${data.length} bytes`)
                    part = (await github.rest.repos.uploadReleaseAsset({owner, repo, release_id: ids[tag], name: `${name}.part`, data,
                        headers: {'content-type': 'application/octet-stream', 'content-length': data.length}})).data
                    have = await assets(tag)
                }
                await drop(have.find(a => a.name === name))
                await github.rest.repos.updateReleaseAsset({owner, repo, asset_id: part.id, name})
                core.info(`uploaded to ${tag}: ${name} (sha256 ${sha})`)
                uploaded.push(`${tag}: ${name}`)
                break
            } catch (e) {
                if (attempt === ATTEMPTS) {
                    core.error(`${name}: not uploaded to ${tag}: ${e.message}`)
                    failed.push(name)
                    break
                }
                core.warning(`${name}: upload ${attempt}/${ATTEMPTS} to ${tag} failed (${e.message}), again in ${wait / 1000}s`)
                await new Promise(r => setTimeout(r, wait))
            }
        }
    }
    if (uploaded.length) await core.summary.addHeading('uploaded', 3).addList(uploaded).write()
    if (failed.length) core.setFailed(`not uploaded: ${failed.join(' ')}`)
}
