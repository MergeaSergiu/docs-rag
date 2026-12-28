# Deploying MiniShop
MiniShop is an invented example app.
## Release steps
Merge to main, wait for the build, then run `./deploy.sh staging`. Production needs approval from the release owner.
## Rollback
Run `./deploy.sh rollback` to restore the previous version. Database migrations are not reverted automatically.
